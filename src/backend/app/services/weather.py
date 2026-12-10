"""Destination weather adapter for the itinerary view (Issue #35).

Uses the free Open-Meteo APIs (no API key needed):
- geocoding:  https://geocoding-api.open-meteo.com/v1/search
- forecast:   https://api.open-meteo.com/v1/forecast          (trip within the next 16 days)
- archive:    https://archive-api.open-meteo.com/v1/archive   (seasonal estimate / past trips)

Which data is used for a trip:
- every trip day within the forecast window  -> "forecast"
- trip already finished                      -> "observed" (actual recorded weather)
- otherwise (further than 16 days ahead)     -> "seasonal": average of the same calendar dates
                                                in the previous SEASONAL_YEARS years

Weather is informational only: it never changes the budget. Any provider failure returns
`available: false` (HTTP 200) so the itinerary page keeps working.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GEOCODING_URL = os.getenv("WEATHER_GEOCODING_URL", "https://geocoding-api.open-meteo.com/v1/search")
FORECAST_URL = os.getenv("WEATHER_FORECAST_URL", "https://api.open-meteo.com/v1/forecast")
ARCHIVE_URL = os.getenv("WEATHER_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")
TIMEOUT_SECONDS = float(os.getenv("WEATHER_TIMEOUT_SECONDS", "8"))

FORECAST_DAYS = 16
ARCHIVE_DELAY_DAYS = 5          # archive data lags a few days behind today
SEASONAL_YEARS = 2
CACHE_TTL_FORECAST = 60 * 60    # 1 hour
CACHE_TTL_HISTORICAL = 24 * 60 * 60
RAINY_THRESHOLD_MM = 1.0
RAINY_THRESHOLD_PROB = 50

# WMO weather interpretation codes -> short label
WMO_CODES: dict[int, str] = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Rain showers", 81: "Rain showers", 82: "Violent rain showers",
    85: "Snow showers", 86: "Snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail",
}


class WeatherUnavailable(Exception):
    """Raised internally when weather cannot be fetched; turned into `available: false`."""


@dataclass
class _CacheEntry:
    value: Any
    expires_at: float


@dataclass
class WeatherService:
    """Small Open-Meteo client with an in-memory TTL cache (transport injectable for tests)."""

    transport: httpx.BaseTransport | None = None
    today: Any = None  # callable returning date; injectable for tests
    _cache: dict[str, _CacheEntry] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- public -----------------------------------------------------------------

    def trip_weather(self, destination: str, start: date, end: date) -> dict[str, Any]:
        try:
            place = self._geocode(destination)
            days, kind = self._daily(place, start, end)
        except WeatherUnavailable as exc:
            return {"available": False, "reason": str(exc), "is_estimate": True}
        return {
            "available": True,
            "source": "open-meteo",
            "kind": kind,
            "is_estimate": kind != "observed",
            "location": place,
            "days": days,
            "summary": _summarize(days, kind),
            "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        }

    # -- providers --------------------------------------------------------------

    def _today(self) -> date:
        return self.today() if callable(self.today) else date.today()

    def _get(self, url: str, params: dict[str, Any], ttl: int) -> dict[str, Any]:
        key = url + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit.expires_at > now:
                return hit.value
        try:
            with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self.transport) as client:
                response = client.get(url, params=params)
        except httpx.TimeoutException:
            logger.warning("Weather provider timed out")
            raise WeatherUnavailable("Weather service timed out") from None
        except httpx.TransportError as exc:
            logger.warning("Weather provider connection error: %s", type(exc).__name__)
            raise WeatherUnavailable("Weather service unreachable") from None
        if not response.is_success:
            logger.warning("Weather provider returned HTTP %d", response.status_code)
            raise WeatherUnavailable("Weather service error")
        try:
            data = response.json()
        except ValueError:
            raise WeatherUnavailable("Weather service returned invalid data") from None
        if not isinstance(data, dict) or data.get("error"):
            raise WeatherUnavailable("Weather service returned an error")
        with self._lock:
            self._cache[key] = _CacheEntry(data, now + ttl)
        return data

    def _geocode(self, destination: str) -> dict[str, Any]:
        city = (destination or "").split(",")[0].strip()[:100]
        if len(city) < 2:
            raise WeatherUnavailable("Destination not recognised")
        data = self._get(GEOCODING_URL, {"name": city, "count": 1, "language": "en", "format": "json"},
                         CACHE_TTL_HISTORICAL)
        results = data.get("results") or []
        if not results:
            raise WeatherUnavailable("Destination not found by weather service")
        top = results[0]
        try:
            return {
                "name": str(top.get("name", city)),
                "country": str(top.get("country", "")),
                "latitude": float(top["latitude"]),
                "longitude": float(top["longitude"]),
            }
        except (KeyError, TypeError, ValueError):
            raise WeatherUnavailable("Weather service returned invalid location") from None

    def _daily(self, place: dict[str, Any], start: date, end: date) -> tuple[list[dict[str, Any]], str]:
        today = self._today()
        base = {"latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto"}

        if start >= today and end <= today + timedelta(days=FORECAST_DAYS - 1):
            data = self._get(FORECAST_URL, {
                **base,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max",
                "start_date": start.isoformat(), "end_date": end.isoformat(),
            }, CACHE_TTL_FORECAST)
            return _parse_daily(data, start, end), "forecast"

        if end <= today - timedelta(days=ARCHIVE_DELAY_DAYS):
            data = self._get(ARCHIVE_URL, {
                **base,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum",
                "start_date": start.isoformat(), "end_date": end.isoformat(),
            }, CACHE_TTL_HISTORICAL)
            return _parse_daily(data, start, end), "observed"

        # Seasonal estimate: same calendar dates in previous years.
        # The window keeps the trip length even across 29 February.
        length = end - start
        latest_allowed = today - timedelta(days=ARCHIVE_DELAY_DAYS)
        offset = 1
        while _shift_year(start, -offset) + length > latest_allowed:
            offset += 1
        years: list[list[dict[str, Any]]] = []
        for back in range(offset, offset + SEASONAL_YEARS):
            s = _shift_year(start, -back)
            e = s + length
            data = self._get(ARCHIVE_URL, {
                **base,
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum",
                "start_date": s.isoformat(), "end_date": e.isoformat(),
            }, CACHE_TTL_HISTORICAL)
            years.append(_parse_daily(data, s, e))
        return _average_years(years, start), "seasonal"


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February
        return d.replace(year=d.year + years, day=28)


def _num(values: list[Any] | None, i: int) -> float | None:
    if not values or i >= len(values) or values[i] is None:
        return None
    try:
        return round(float(values[i]), 1)
    except (TypeError, ValueError):
        return None


def _parse_daily(data: dict[str, Any], start: date, end: date) -> list[dict[str, Any]]:
    daily = data.get("daily")
    if not isinstance(daily, dict) or not isinstance(daily.get("time"), list):
        raise WeatherUnavailable("Weather service returned invalid data")
    expected = (end - start).days + 1
    times = daily["time"]
    if len(times) < expected:
        raise WeatherUnavailable("Weather service returned incomplete data")
    days = []
    for i in range(expected):
        code = _num(daily.get("weather_code"), i)
        code_int = int(code) if code is not None else None
        days.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "temp_max": _num(daily.get("temperature_2m_max"), i),
            "temp_min": _num(daily.get("temperature_2m_min"), i),
            "precipitation_mm": _num(daily.get("precipitation_sum"), i),
            "precipitation_probability": _num(daily.get("precipitation_probability_max"), i),
            "weather_code": code_int,
            "description": WMO_CODES.get(code_int, "Unknown") if code_int is not None else "Unknown",
        })
    return days


def _avg(values: list[float | None]) -> float | None:
    clean = [v for v in values if v is not None]
    return round(mean(clean), 1) if clean else None


def _average_years(years: list[list[dict[str, Any]]], start: date) -> list[dict[str, Any]]:
    days = []
    for i in range(len(years[0])):
        same_day = [y[i] for y in years if i < len(y)]
        codes = [d["weather_code"] for d in same_day if d["weather_code"] is not None]
        code = max(set(codes), key=codes.count) if codes else None
        rain_share = [1.0 if (d["precipitation_mm"] or 0) >= RAINY_THRESHOLD_MM else 0.0 for d in same_day]
        days.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "temp_max": _avg([d["temp_max"] for d in same_day]),
            "temp_min": _avg([d["temp_min"] for d in same_day]),
            "precipitation_mm": _avg([d["precipitation_mm"] for d in same_day]),
            "precipitation_probability": round(mean(rain_share) * 100) if rain_share else None,
            "weather_code": code,
            "description": WMO_CODES.get(code, "Unknown") if code is not None else "Unknown",
        })
    return days


def _is_rainy(day: dict[str, Any]) -> bool:
    if (day.get("precipitation_mm") or 0) >= RAINY_THRESHOLD_MM:
        return True
    return (day.get("precipitation_probability") or 0) >= RAINY_THRESHOLD_PROB


def _summarize(days: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    avg_max = _avg([d["temp_max"] for d in days])
    avg_min = _avg([d["temp_min"] for d in days])
    rainy = sum(1 for d in days if _is_rainy(d))
    prefix = {
        "forecast": "Forecast",
        "observed": "Recorded weather",
        "seasonal": f"Typical weather for these dates (average of the last {SEASONAL_YEARS} years)",
    }[kind]
    parts = [prefix + ":"]
    if avg_max is not None and avg_min is not None:
        parts.append(f"{avg_min:.0f}–{avg_max:.0f} °C")
    parts.append(f"{rainy} of {len(days)} day(s) with rain likely" if rainy else "little or no rain expected")
    tips = []
    if avg_max is not None and avg_max >= 30:
        tips.append("Hot: plan indoor or shaded activities around midday.")
    if avg_min is not None and avg_min <= 5:
        tips.append("Cold: pack warm layers.")
    if rainy:
        tips.append("Pack an umbrella and keep an indoor backup activity.")
    return {
        "avg_temp_max": avg_max,
        "avg_temp_min": avg_min,
        "rainy_days": rainy,
        "text": " ".join(parts[:1]) + " " + ", ".join(parts[1:]),
        "tips": tips,
    }


_default_service = WeatherService()


def get_weather_service() -> WeatherService:
    """FastAPI dependency (override in tests with a WeatherService using httpx.MockTransport)."""
    return _default_service
