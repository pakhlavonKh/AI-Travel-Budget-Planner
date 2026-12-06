#!/usr/bin/env python3
"""Deterministic PostgreSQL schema, migration, and seed runner for AI Travel Planner.

Uses only the Python standard library and works with any of:
  1. Installed Python PostgreSQL driver (psycopg v3 or psycopg2)
  2. Local PostgreSQL CLI (`psql`)
  3. A running PostgreSQL Docker container (`--docker-container <name>`)
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, unquote, urlparse, urlunparse

DB_DIR = Path(__file__).resolve().parent
REPO_ROOT = DB_DIR.parent.parent
SCHEMA_DIR = DB_DIR / "schema"
MIGRATIONS_DIR = DB_DIR / "migrations"
SEED_DIR = DB_DIR / "seed"
DEFAULT_DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/ai_travel_planner"
SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


class RunnerError(RuntimeError):
    """Raised when database configuration, connectivity, or SQL execution fails."""


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from `.env` without overriding existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def normalize_database_url(raw_url: str) -> tuple[str, dict[str, str]]:
    """Normalize SQLAlchemy/libpq URLs into a standard PostgreSQL URI and metadata."""
    cleaned = raw_url.strip()
    if cleaned.startswith("postgresql+psycopg2://"):
        cleaned = "postgresql://" + cleaned[len("postgresql+psycopg2://"):]
    elif cleaned.startswith("postgresql+psycopg://"):
        cleaned = "postgresql://" + cleaned[len("postgresql+psycopg://"):]
    elif cleaned.startswith("postgres://"):
        cleaned = "postgresql://" + cleaned[len("postgres://"):]

    parsed = urlparse(cleaned)
    if parsed.scheme != "postgresql":
        raise RunnerError(f"Unsupported DATABASE_URL scheme '{parsed.scheme}'. Expected postgresql://.")

    dbname = unquote(parsed.path.lstrip("/"))
    if not dbname:
        raise RunnerError("DATABASE_URL must specify a database name (e.g. /ai_travel_planner).")
    if not SAFE_IDENTIFIER_RE.match(dbname):
        raise RunnerError(
            f"Unsupported database name '{dbname}'. Use letters, digits, underscores, or hyphens."
        )

    info = {
        "host": parsed.hostname or "localhost",
        "port": str(parsed.port or 5432),
        "user": unquote(parsed.username or "postgres"),
        "password": unquote(parsed.password or ""),
        "dbname": dbname,
    }
    return cleaned, info


def mask_url(raw_url: str) -> str:
    """Return a connection string safe for console output with password masked."""
    parsed = urlparse(raw_url)
    if parsed.password is None:
        return raw_url
    user = parsed.username or ""
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{user}:****@{host}{port}"
    return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))


def with_dbname(raw_url: str, dbname: str) -> str:
    """Return a copy of `raw_url` targeting `dbname`."""
    parsed = urlparse(raw_url)
    return urlunparse(
        (parsed.scheme, parsed.netloc, "/" + quote(dbname), parsed.params, parsed.query, parsed.fragment)
    )


def quote_ident(identifier: str) -> str:
    """Quote a PostgreSQL identifier safely."""
    return '"' + identifier.replace('"', '""') + '"'


def quote_literal(value: str) -> str:
    """Quote a PostgreSQL string literal safely."""
    return "'" + value.replace("'", "''") + "'"


def normalize_sql(sql_text: str) -> str:
    """Normalize line endings so migration checksums match across OSes."""
    return sql_text.replace("\r\n", "\n").replace("\r", "\n")


def file_checksum(path: Path) -> str:
    """Compute SHA-256 hex digest of normalized SQL file contents."""
    normalized = normalize_sql(path.read_text(encoding="utf-8"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def ensure_atomic_sql(sql_text: str) -> str:
    """Wrap SQL in BEGIN/COMMIT unless it already starts an explicit transaction."""
    no_block_comments = re.sub(r"/\*.*?\*/", "", normalize_sql(sql_text), flags=re.DOTALL)
    stripped_lines = [
        line.strip()
        for line in no_block_comments.splitlines()
        if line.strip() and not line.strip().startswith("--")
    ]
    if stripped_lines and re.match(r"^BEGIN\s*;?$", stripped_lines[0], re.IGNORECASE):
        return sql_text
    return f"BEGIN;\n{sql_text.rstrip()}\nCOMMIT;\n"


class DbExecutor(Protocol):
    """Minimal interface for running SQL statements and queries against PostgreSQL."""

    name: str

    def query_rows(self, url: str, sql: str) -> list[tuple[str, ...]]:
        """Execute a read query and return stringified rows."""

    def execute_sql(self, url: str, sql: str) -> None:
        """Execute one or more SQL statements atomically."""


class PsqlExecutor:
    """Execute SQL via local `psql` or `docker exec -i <container> psql`."""

    def __init__(self, psql_bin: str | None = None, docker_container: str | None = None) -> None:
        self.psql_bin = psql_bin
        self.docker_container = docker_container
        self.name = f"docker:{docker_container}" if docker_container else "psql"

    def _run(self, url: str, sql: str, *, tuples_only: bool = False) -> str:
        _, info = normalize_database_url(url)
        if self.docker_container:
            cmd = [
                "docker",
                "exec",
                "-i",
                "-e",
                f"PGPASSWORD={info['password']}",
                self.docker_container,
                "psql",
                "-U",
                info["user"],
                "-d",
                info["dbname"],
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
            ]
            env = os.environ.copy()
        else:
            assert self.psql_bin is not None
            cmd = [
                self.psql_bin,
                with_dbname(url, info["dbname"]),
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
            ]
            env = os.environ.copy()
            if info["password"]:
                env["PGPASSWORD"] = info["password"]

        if tuples_only:
            cmd.extend(["-t", "-A", "-F", "\t"])
        else:
            cmd.append("-q")

        result = subprocess.run(
            cmd,
            input=sql,
            text=True,
            encoding="utf-8",
            capture_output=True,
            env=env,
        )
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            raise RunnerError(err or f"`{self.name}` exited with status {result.returncode}")
        return result.stdout

    def query_rows(self, url: str, sql: str) -> list[tuple[str, ...]]:
        output = self._run(url, sql, tuples_only=True)
        rows: list[tuple[str, ...]] = []
        for line in output.splitlines():
            if line:
                rows.append(tuple(line.split("\t")))
        return rows

    def execute_sql(self, url: str, sql: str) -> None:
        self._run(url, sql, tuples_only=False)


class PsycopgExecutor:
    """Execute SQL using installed `psycopg` (v3) or `psycopg2`."""

    def __init__(self, driver_name: str, module: object) -> None:
        self.name = driver_name
        self._mod = module

    def _connect(self, url: str):
        conn = self._mod.connect(url)  # type: ignore[attr-defined]
        conn.autocommit = True
        return conn

    def query_rows(self, url: str, sql: str) -> list[tuple[str, ...]]:
        conn = None
        try:
            conn = self._connect(url)
            with conn.cursor() as cur:
                cur.execute(sql)
                fetched = cur.fetchall()
            return [tuple("" if v is None else str(v) for v in row) for row in fetched]
        except Exception as exc:
            raise RunnerError(str(exc)) from exc
        finally:
            if conn is not None:
                conn.close()

    def execute_sql(self, url: str, sql: str) -> None:
        conn = None
        try:
            conn = self._connect(url)
            with conn.cursor() as cur:
                cur.execute(sql)
        except Exception as exc:
            raise RunnerError(str(exc)) from exc
        finally:
            if conn is not None:
                conn.close()


def select_executor(preferred: str, docker_container: str | None) -> DbExecutor:
    """Choose the SQL execution backend based on flags and installed tools."""
    if docker_container:
        if not shutil.which("docker"):
            raise RunnerError("`docker` executable not found on PATH.")
        return PsqlExecutor(docker_container=docker_container)

    if preferred in ("auto", "psycopg"):
        for mod_name in ("psycopg", "psycopg2"):
            try:
                module = __import__(mod_name)
                return PsycopgExecutor(mod_name, module)
            except ImportError:
                continue
        if preferred == "psycopg":
            raise RunnerError("Neither `psycopg` nor `psycopg2` is installed in this Python environment.")

    if preferred in ("auto", "psql"):
        psql_bin = shutil.which("psql")
        if psql_bin:
            return PsqlExecutor(psql_bin=psql_bin)
        if preferred == "psql":
            raise RunnerError("`psql` executable not found on PATH.")

    raise RunnerError(
        "No PostgreSQL client available. Install PostgreSQL CLI (`psql`), install `psycopg2-binary` / `psycopg`, "
        "or pass `--docker-container <container_name>`."
    )


def discover_schema_files() -> list[Path]:
    """Return ordered schema and migration SQL files."""
    files: list[Path] = []
    if SCHEMA_DIR.is_dir():
        files.extend(sorted(SCHEMA_DIR.glob("*.sql"), key=lambda p: p.name))
    if MIGRATIONS_DIR.is_dir():
        files.extend(sorted(MIGRATIONS_DIR.glob("*.sql"), key=lambda p: p.name))
    return files


def discover_seed_files() -> list[Path]:
    """Return ordered seed SQL files."""
    if not SEED_DIR.is_dir():
        return []
    return sorted(SEED_DIR.glob("*.sql"), key=lambda p: p.name)


def relative_key(path: Path) -> str:
    """Return deterministic POSIX key relative to `src/database/`."""
    return path.relative_to(DB_DIR).as_posix()


def database_exists(executor: DbExecutor, maintenance_url: str, dbname: str) -> bool:
    rows = executor.query_rows(
        maintenance_url,
        f"SELECT 1 FROM pg_database WHERE datname = {quote_literal(dbname)};",
    )
    return bool(rows)


def ensure_database(executor: DbExecutor, url: str, dbname: str) -> None:
    """Create the target database if it does not yet exist."""
    maintenance_url = with_dbname(url, "postgres")
    if database_exists(executor, maintenance_url, dbname):
        return
    print(f"[create] Creating database {quote_ident(dbname)}...")
    executor.execute_sql(maintenance_url, f"CREATE DATABASE {quote_ident(dbname)};")


def ensure_migrations_table(executor: DbExecutor, url: str) -> None:
    """Create the migration ledger table if missing."""
    executor.execute_sql(
        url,
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            filename   VARCHAR(255) PRIMARY KEY,
            checksum   VARCHAR(64) NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """,
    )


def fetch_applied_migrations(executor: DbExecutor, url: str) -> dict[str, tuple[str, str]]:
    """Return mapping of `filename -> (checksum, applied_at)`."""
    has_table = executor.query_rows(
        url,
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'schema_migrations';",
    )
    if not has_table:
        return {}
    rows = executor.query_rows(
        url,
        "SELECT filename, checksum, applied_at::text FROM schema_migrations ORDER BY filename;",
    )
    return {row[0]: (row[1], row[2] if len(row) > 2 else "") for row in rows}


def apply_migrations(executor: DbExecutor, url: str) -> None:
    """Apply all pending schema and migration files deterministically."""
    ensure_migrations_table(executor, url)
    applied = fetch_applied_migrations(executor, url)
    files = discover_schema_files()
    if not files:
        print("[warn] No SQL schema/migration files found.")
        return

    for path in files:
        key = relative_key(path)
        checksum = file_checksum(path)
        if key in applied:
            recorded_checksum, _ = applied[key]
            if recorded_checksum != checksum:
                raise RunnerError(
                    f"Checksum mismatch for already-applied file '{key}'. "
                    "Add a new numbered migration file, or run `reset --yes` to rebuild your local database."
                )
            print(f"[skip]  {key} (already applied)")
            continue

        print(f"[apply] {key}...")
        sql_text = ensure_atomic_sql(path.read_text(encoding="utf-8"))
        executor.execute_sql(url, sql_text)
        executor.execute_sql(
            url,
            (
                "INSERT INTO schema_migrations (filename, checksum) "
                f"VALUES ({quote_literal(key)}, {quote_literal(checksum)});"
            ),
        )


def apply_seeds(executor: DbExecutor, url: str) -> None:
    """Execute idempotent seed SQL scripts in deterministic order."""
    seed_files = discover_seed_files()
    if not seed_files:
        print("[seed]  No seed files found in src/database/seed/; skipping.")
        return
    for path in seed_files:
        key = relative_key(path)
        print(f"[seed]  {key}...")
        sql_text = ensure_atomic_sql(path.read_text(encoding="utf-8"))
        executor.execute_sql(url, sql_text)


def reset_database(executor: DbExecutor, url: str, dbname: str, *, schema_only: bool) -> None:
    """Drop and recreate either the database or the `public` schema."""
    if schema_only:
        ensure_database(executor, url, dbname)
        print(f"[reset] Recreating public schema in {quote_ident(dbname)}...")
        executor.execute_sql(url, "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
        return

    maintenance_url = with_dbname(url, "postgres")
    print(f"[reset] Recreating database {quote_ident(dbname)}...")
    executor.execute_sql(
        maintenance_url,
        f"DROP DATABASE IF EXISTS {quote_ident(dbname)} WITH (FORCE);",
    )
    executor.execute_sql(maintenance_url, f"CREATE DATABASE {quote_ident(dbname)};")


def print_status(executor: DbExecutor, url: str, dbname: str) -> None:
    """Print migration and seed status for the target database."""
    print(f"Target:   {mask_url(url)}")
    print(f"Executor: {executor.name}")
    maintenance_url = with_dbname(url, "postgres")
    if not database_exists(executor, maintenance_url, dbname):
        print(f"Database '{dbname}' does not exist yet. Run `init` to create and initialize it.")
        return

    applied = fetch_applied_migrations(executor, url)
    schema_files = discover_schema_files()
    seed_files = discover_seed_files()

    print("\nSchema & migrations:")
    if not schema_files:
        print("  (none)")
    for path in schema_files:
        key = relative_key(path)
        checksum = file_checksum(path)
        if key in applied:
            recorded_checksum, applied_at = applied[key]
            state = "applied" if recorded_checksum == checksum else "MODIFIED"
            print(f"  [{state:8}] {key} ({applied_at})")
        else:
            print(f"  [pending ] {key}")

    print("\nSeed scripts:")
    if not seed_files:
        print("  (none in src/database/seed/)")
    for path in seed_files:
        print(f"  [ready   ] {relative_key(path)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bootstrap, migrate, seed, or reset the AI Travel Planner PostgreSQL database.",
    )
    parser.add_argument(
        "--database-url",
        help="PostgreSQL URL (defaults to DATABASE_URL from .env / environment).",
    )
    parser.add_argument(
        "--driver",
        choices=("auto", "psycopg", "psql"),
        default="auto",
        help="Execution backend to use (default: auto).",
    )
    parser.add_argument(
        "--docker-container",
        help="Run psql inside the named Docker container instead of a local client.",
    )

    subparsers = parser.add_subparsers(dest="command")

    init_p = subparsers.add_parser("init", help="Create DB if missing, apply schema/migrations, and load seeds.")
    init_p.add_argument("--no-seed", action="store_true", help="Skip running seed scripts.")

    subparsers.add_parser("migrate", help="Create DB if missing and apply pending schema/migration scripts.")
    subparsers.add_parser("seed", help="Run seed SQL scripts in src/database/seed/.")

    reset_p = subparsers.add_parser("reset", help="Drop & recreate the database, then run init.")
    reset_p.add_argument("-y", "--yes", action="store_true", help="Confirm destructive reset without prompting.")
    reset_p.add_argument("--no-seed", action="store_true", help="Skip running seed scripts after reset.")
    reset_p.add_argument(
        "--schema-only",
        action="store_true",
        help="Drop and recreate the public schema instead of dropping the database.",
    )

    subparsers.add_parser("status", help="Show applied/pending schema migrations and seed scripts.")
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv(REPO_ROOT / ".env")
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "init"

    raw_url = args.database_url or os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL
    url, info = normalize_database_url(raw_url)
    executor = select_executor(args.driver, args.docker_container)

    if command == "status":
        print_status(executor, url, info["dbname"])
        return 0

    if command == "init":
        ensure_database(executor, url, info["dbname"])
        apply_migrations(executor, url)
        if not getattr(args, "no_seed", False):
            apply_seeds(executor, url)
        print("[done]  Database initialization complete.")
        return 0

    if command == "migrate":
        ensure_database(executor, url, info["dbname"])
        apply_migrations(executor, url)
        print("[done]  Database migrations complete.")
        return 0

    if command == "seed":
        maintenance_url = with_dbname(url, "postgres")
        if not database_exists(executor, maintenance_url, info["dbname"]):
            raise RunnerError(f"Database '{info['dbname']}' does not exist. Run `init` first.")
        apply_seeds(executor, url)
        print("[done]  Database seeding complete.")
        return 0

    if command == "reset":
        if not args.yes:
            reply = input(
                f"This will erase all data in '{info['dbname']}' ({mask_url(url)}). Continue? [y/N]: "
            ).strip().lower()
            if reply not in ("y", "yes"):
                print("Aborted.")
                return 1
        reset_database(executor, url, info["dbname"], schema_only=args.schema_only)
        apply_migrations(executor, url)
        if not args.no_seed:
            apply_seeds(executor, url)
        print("[done]  Database reset complete.")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RunnerError as err:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)
