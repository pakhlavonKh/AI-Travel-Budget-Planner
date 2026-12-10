"""Daily exchange rates with timestamps (Issue #36).

Rates come from the free Frankfurter API (European Central Bank reference rates, no API key):
    GET https://api.frankfurter.dev/v1/latest?base=USD&symbols=EUR,GBP,TRY,JPY

- Rates are cached in memory (ECB publishes once per working day around 16:00 CET).
- If the API is unavailable, the last good live rates are reused; if there are none, the static
  rates from `src/database/seed/destination_costs.json` are used. Budget calculation never fails
  because of exchange rates, and the source + timestamp of the rates used is always disclosed.
- Set LIVE_EXCHANGE_RATES=false to always use the static rates (tests, offline demos).

All arithmetic uses Decimal.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.constants import CURRENCIES

logger = logging.getLogger(__name__)

FX_API_URL = os.getenv("EXCHANGE_RATES_URL", "https://api.frankfurter.dev/v1/latest")
FX_TIMEOUT_SECONDS = float(os.getenv("EXCHANGE_RATES_TIMEOUT_SECONDS", "5"))
CACHE_TTL_SECONDS = 6 * 60 * 60     # refresh at most every 6 hours
RETRY_AFTER_FAILURE_SECONDS = 10 * 60
BASE_CURRENCY = "USD"

SOURCE_LIVE = "ecb_frankfurter"
SOURCE_STALE = "ecb_frankfurter_cached"
SOURCE_STATIC = "static_fallback"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def live_rates_enabled() -> bool:
    return os.getenv("LIVE_EXCHANGE_RATES", "true").strip().lower() not in ("0", "false", "no", "off")


@dataclass(frozen=True)
class RateSnapshot:
    """Units of each currency per 1 USD, plus where and when the rates come from."""

    rates: dict[str, Decimal]
    timestamp: str | None   # ISO date/time the rates are valid for
    source: str

    def rate(self, currency: str) -> Decimal:
        return self.rates[currency]

    def cross_rate(self, from_currency: str, to_currency: str) -> Decimal:
        """Multiply an amount in `from_currency` by this to get `to_currency`."""
        return self.rates[to_currency] / self.rates[from_currency]


def static_snapshot() -> RateSnapshot:
    """Rates bundled with the seed data (used when live rates are disabled or unavailable)."""
    from app.services.budget_calculator import DEFAULT_EXCHANGE_RATES, load_destination_costs

    data = load_destination_costs()
    raw = data.get("exchange_rates_from_usd") or DEFAULT_EXCHANGE_RATES
    rates = {c: Decimal(str(raw.get(c, DEFAULT_EXCHANGE_RATES[c]))) for c in CURRENCIES}
    rates[BASE_CURRENCY] = Decimal("1")
    return RateSnapshot(rates=rates, timestamp=data.get("exchange_rate_timestamp"), source=SOURCE_STATIC)


def _parse_response(data: Any) -> RateSnapshot:
    if not isinstance(data, dict) or str(data.get("base", "")).upper() != BASE_CURRENCY:
        raise ValueError("unexpected base currency")
    raw = data.get("rates")
    if not isinstance(raw, dict):
        raise ValueError("missing rates")
    rates: dict[str, Decimal] = {BASE_CURRENCY: Decimal("1")}
    for currency in CURRENCIES:
        if currency == BASE_CURRENCY:
            continue
        try:
            value = Decimal(str(raw[currency]))
        except (KeyError, InvalidOperation) as exc:
            raise ValueError(f"missing or invalid rate for {currency}") from exc
        if not value.is_finite() or value <= 0:
            raise ValueError(f"non-positive rate for {currency}")
        rates[currency] = value
    rate_date = data.get("date")
    timestamp = f"{rate_date}T00:00:00Z" if isinstance(rate_date, str) and len(rate_date) == 10 else _utc_now_iso()
    return RateSnapshot(rates=rates, timestamp=timestamp, source=SOURCE_LIVE)


@dataclass
class ExchangeRateService:
    """Fetches and caches daily rates; transport and clock are injectable for tests."""

    transport: httpx.BaseTransport | None = None
    clock: Any = time.monotonic
    _cached: RateSnapshot | None = None
    _cached_at: float = 0.0
    _retry_after: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def get_rates(self) -> RateSnapshot:
        if not live_rates_enabled():
            return static_snapshot()
        now = self.clock()
        with self._lock:
            if self._cached and now - self._cached_at < CACHE_TTL_SECONDS:
                return self._cached
            if now < self._retry_after:
                return self._fallback()
        snapshot = self._fetch()
        with self._lock:
            if snapshot is None:
                self._retry_after = now + RETRY_AFTER_FAILURE_SECONDS
                return self._fallback()
            self._cached, self._cached_at, self._retry_after = snapshot, now, 0.0
            return snapshot

    def _fallback(self) -> RateSnapshot:
        if self._cached is not None:
            stale = self._cached
            return RateSnapshot(rates=stale.rates, timestamp=stale.timestamp, source=SOURCE_STALE)
        return static_snapshot()

    def _fetch(self) -> RateSnapshot | None:
        symbols = ",".join(c for c in CURRENCIES if c != BASE_CURRENCY)
        try:
            with httpx.Client(timeout=FX_TIMEOUT_SECONDS, transport=self.transport) as client:
                response = client.get(FX_API_URL, params={"base": BASE_CURRENCY, "symbols": symbols})
            if not response.is_success:
                logger.warning("Exchange rate API returned HTTP %d", response.status_code)
                return None
            return _parse_response(response.json())
        except httpx.HTTPError as exc:
            logger.warning("Exchange rate API unavailable: %s", type(exc).__name__)
        except ValueError as exc:
            logger.warning("Exchange rate API returned invalid data: %s", exc)
        return None


_default_service = ExchangeRateService()


def get_exchange_rate_service() -> ExchangeRateService:
    return _default_service


def current_rates() -> RateSnapshot:
    return _default_service.get_rates()
