"""Weather adapter & endpoint tests (Issue #35). Open-Meteo is simulated with httpx.MockTransport."""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.services.weather import WeatherService, get_weather_service
from conftest import auth_headers, trip_payload

TODAY = date(2027, 3, 1)


def daily_payload(start: str, end: str, tmax=20.0, tmin=10.0, rain=0.0, prob=10, code=1, with_prob=True):
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    n = (e - s).days + 1
    daily = {
        "time": [(s + timedelta(days=i)).isoformat() for i in range(n)],
        "weather_code": [code] * n,
        "temperature_2m_max": [tmax] * n,
        "temperature_2m_min": [tmin] * n,
        "precipitation_sum": [rain] * n,
    }
    if with_prob:
        daily["precipitation_probability_max"] = [prob] * n
    return {"daily": daily}


class FakeOpenMeteo:
    """Scripted Open-Meteo: records requests, can fail on demand."""

    def __init__(self, fail_with=None, geocode_results=None, archive_by_year=None, forecast=None):
        self.fail_with = fail_with
        self.geocode_results = geocode_results
        self.archive_by_year = archive_by_year or {}
        self.forecast = forecast or {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_with is not None:
            if isinstance(self.fail_with, Exception):
                raise self.fail_with
            return httpx.Response(self.fail_with, json={"reason": "down"})
        q = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        host = request.url.host
        if host.startswith("geocoding"):
            results = self.geocode_results if self.geocode_results is not None else [
                {"name": "Rome", "country": "Italy", "latitude": 41.89, "longitude": 12.48}]
            return httpx.Response(200, json={"results": results} if results else {})
        if host.startswith("archive"):
            year = int(q["start_date"][:4])
            kw = self.archive_by_year.get(year, {})
            return httpx.Response(200, json=daily_payload(q["start_date"], q["end_date"], with_prob=False, **kw))
        return httpx.Response(200, json=daily_payload(q["start_date"], q["end_date"], **self.forecast))

    def hosts(self):
        return [r.url.host.split(".")[0] for r in self.requests]


def service(fake):
    return WeatherService(transport=httpx.MockTransport(fake), today=lambda: TODAY)


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


def test_forecast_for_trip_within_16_days():
    fake = FakeOpenMeteo(forecast={"tmax": 24, "tmin": 14, "prob": 70, "code": 61})
    result = service(fake).trip_weather("Rome, Italy", TODAY + timedelta(days=3), TODAY + timedelta(days=5))
    assert result["available"] is True
    assert result["kind"] == "forecast"
    assert result["location"]["name"] == "Rome"
    assert len(result["days"]) == 3
    assert result["days"][0]["date"] == (TODAY + timedelta(days=3)).isoformat()
    assert result["days"][0]["description"] == "Light rain"
    assert result["summary"]["rainy_days"] == 3
    assert "umbrella" in " ".join(result["summary"]["tips"])
    assert fake.hosts() == ["geocoding-api", "api"]


def test_seasonal_estimate_for_trip_far_ahead_averages_previous_years():
    fake = FakeOpenMeteo(archive_by_year={2026: {"tmax": 30, "tmin": 20}, 2025: {"tmax": 34, "tmin": 22, "rain": 5}})
    start = date(2027, 7, 10)
    result = service(fake).trip_weather("Rome", start, start + timedelta(days=1))
    assert result["kind"] == "seasonal"
    assert result["is_estimate"] is True
    day = result["days"][0]
    assert day["date"] == "2027-07-10"
    assert day["temp_max"] == 32.0 and day["temp_min"] == 21.0
    assert day["precipitation_probability"] == 50  # rained in 1 of 2 years
    assert result["summary"]["avg_temp_max"] == 32.0
    assert any("Hot" in tip for tip in result["summary"]["tips"])
    assert fake.hosts().count("archive-api") == 2


def test_observed_weather_for_past_trip():
    fake = FakeOpenMeteo(archive_by_year={2026: {"tmax": 8, "tmin": 2}})
    result = service(fake).trip_weather("Rome", date(2026, 12, 1), date(2026, 12, 2))
    assert result["kind"] == "observed"
    assert result["is_estimate"] is False
    assert any("Cold" in tip for tip in result["summary"]["tips"])


def test_feb_29_is_handled_for_seasonal_lookup():
    fake = FakeOpenMeteo()
    result = service(fake).trip_weather("Rome", date(2028, 2, 28), date(2028, 3, 1))
    assert result["available"] is True
    assert len(result["days"]) == 3


def test_results_are_cached():
    fake = FakeOpenMeteo()
    svc = service(fake)
    start = TODAY + timedelta(days=2)
    svc.trip_weather("Rome", start, start)
    first = len(fake.requests)
    svc.trip_weather("Rome", start, start)
    assert len(fake.requests) == first


def test_destination_city_part_is_used_for_geocoding():
    fake = FakeOpenMeteo()
    service(fake).trip_weather("Rome, Italy", TODAY, TODAY)
    assert fake.requests[0].url.params["name"] == "Rome"


# --- Failures fall back gracefully ------------------------------------------


@pytest.mark.parametrize(
    "fail_with",
    [500, 503, 429, httpx.ReadTimeout("slow"), httpx.ConnectError("offline")],
)
def test_provider_failures_return_unavailable(fail_with):
    result = service(FakeOpenMeteo(fail_with=fail_with)).trip_weather("Rome", TODAY, TODAY)
    assert result["available"] is False
    assert result["reason"]


def test_unknown_destination_returns_unavailable():
    result = service(FakeOpenMeteo(geocode_results=[])).trip_weather("Atlantis", TODAY, TODAY)
    assert result == {"available": False, "reason": "Destination not found by weather service", "is_estimate": True}


def test_malformed_provider_payload_returns_unavailable():
    def handler(request):
        if request.url.host.startswith("geocoding"):
            return httpx.Response(200, json={"results": [{"name": "Rome", "latitude": 1, "longitude": 2}]})
        return httpx.Response(200, json={"daily": {"time": []}})

    svc = WeatherService(transport=httpx.MockTransport(handler), today=lambda: TODAY)
    assert svc.trip_weather("Rome", TODAY, TODAY + timedelta(days=1))["available"] is False


def test_failures_are_not_cached():
    fake = FakeOpenMeteo(fail_with=503)
    svc = service(fake)
    assert svc.trip_weather("Rome", TODAY, TODAY)["available"] is False
    fake.fail_with = None
    assert svc.trip_weather("Rome", TODAY, TODAY)["available"] is True


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@pytest.fixture()
def weather_client(client):
    fake = FakeOpenMeteo()
    client.app.dependency_overrides[get_weather_service] = lambda: service(fake)
    return client


def test_endpoint_returns_weather_for_owner(weather_client, user_a):
    headers = auth_headers(user_a["token"])
    trip = weather_client.post("/api/trips", json=trip_payload(), headers=headers).json()
    response = weather_client.get(f"/api/trips/{trip['id']}/weather", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert len(body["days"]) == trip["duration_days"]


def test_endpoint_requires_auth_and_ownership(weather_client, user_a, user_b):
    trip = weather_client.post("/api/trips", json=trip_payload(), headers=auth_headers(user_a["token"])).json()
    assert weather_client.get(f"/api/trips/{trip['id']}/weather").status_code == 401
    assert weather_client.get(
        f"/api/trips/{trip['id']}/weather", headers=auth_headers(user_b["token"])
    ).status_code == 404


def test_endpoint_failure_does_not_break_trip(client, user_a):
    client.app.dependency_overrides[get_weather_service] = lambda: service(FakeOpenMeteo(fail_with=503))
    headers = auth_headers(user_a["token"])
    trip = client.post("/api/trips", json=trip_payload(), headers=headers).json()
    weather = client.get(f"/api/trips/{trip['id']}/weather", headers=headers)
    assert weather.status_code == 200
    assert weather.json()["available"] is False
    assert client.get(f"/api/trips/{trip['id']}", headers=headers).status_code == 200
