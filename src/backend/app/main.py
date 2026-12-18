"""FastAPI application entrypoint for AI Travel Planner."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.admin import router as admin_router
from app.api.routes.auth import router as auth_router
from app.api.routes.itineraries import router as itineraries_router
from app.api.routes.shares import shared_router, trip_share_router
from app.api.routes.trips import router as trips_router
from app.api.routes.users import router as users_router
from app.api.routes.weather import router as weather_router
from app.core.config import settings
from app.core.exceptions import FieldValidationError


def _format_validation_field(loc: tuple[object, ...]) -> str:
    """Extract a readable field name from a Pydantic validation error location tuple."""
    parts = [str(part) for part in loc if part not in ("body", "query", "path")]
    return ".".join(parts) if parts else "request"


def create_app() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data: https://fastapi.tiangolo.com; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "field": _format_validation_field(err.get("loc", ())),
                "message": err.get("msg", "Invalid value"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Validation failed", "errors": errors},
        )

    @application.exception_handler(FieldValidationError)
    async def field_validation_exception_handler(
        _request: Request, exc: FieldValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "detail": "Validation failed",
                "errors": [{"field": exc.field, "message": exc.message}],
            },
        )

    @application.get(f"{settings.API_PREFIX}/health", tags=["health"])
    def health_check() -> dict[str, str]:
        """Return basic API health status."""
        return {"status": "ok"}

    application.include_router(admin_router, prefix=settings.API_PREFIX)
    application.include_router(auth_router, prefix=settings.API_PREFIX)
    application.include_router(users_router, prefix=settings.API_PREFIX)
    application.include_router(trips_router, prefix=settings.API_PREFIX)
    application.include_router(itineraries_router, prefix=settings.API_PREFIX)
    application.include_router(weather_router, prefix=settings.API_PREFIX)
    application.include_router(trip_share_router, prefix=settings.API_PREFIX)
    application.include_router(shared_router, prefix=settings.API_PREFIX)

    return application


app = create_app()
