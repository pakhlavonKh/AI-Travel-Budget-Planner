"""LLM response parsing, itinerary validation and provider error-handling tests (Issue #31).

All LLM calls are simulated with httpx.MockTransport / FakeLLMClient: no API quota is used.
"""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.services.itinerary_validator import (
    ItineraryValidationError,
    parse_and_validate_itinerary,
)
from app.services.llm_client import (
    FakeLLMClient,
    LLMClient,
    LLMNotConfiguredError,
    LLMServiceError,
    LLMTimeoutError,
    OpenAICompatibleClient,
    get_llm_client,
    parse_json_object,
)

SECRET_KEY = "sk-test-SUPER-SECRET-key-1234567890"
MESSAGES = [{"role": "user", "content": "plan a trip"}]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def activity(period="Morning", title="Colosseum", category="Attractions & Activities", cost=20.0, **extra):
    return {"period": period, "title": title, "description": "desc", "category": category,
            "cost": cost, "location": "Rome", **extra}


def balanced_day(n):
    return {
        "day_number": n,
        "title": f"Day {n}",
        "activities": [
            activity("Morning", "Colosseum"),
            activity("Afternoon", "Lunch", category="Food", cost=30),
            activity("Evening", "Walk", cost=0),
        ],
    }


def itinerary(days=2):
    return {"days": [balanced_day(n) for n in range(1, days + 1)]}


def chat_response(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


class Recorder:
    """httpx.MockTransport handler that replays a scripted list of responses/exceptions."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step


def make_client(*steps, max_retries=2):
    recorder = Recorder(*steps)
    sleeps: list[float] = []
    client = OpenAICompatibleClient(
        SECRET_KEY,
        "test-model",
        base_url="https://llm.example.test/v1",
        max_retries=max_retries,
        transport=httpx.MockTransport(recorder),
        sleep=sleeps.append,
    )
    return client, recorder, sleeps


def ok(content: str) -> httpx.Response:
    return httpx.Response(200, json=chat_response(content))


# ---------------------------------------------------------------------------
# 1) Parsing valid JSON and JSON wrapped in markdown code fences
# ---------------------------------------------------------------------------


def test_parse_plain_json():
    assert parse_json_object(json.dumps(itinerary())) == itinerary()


@pytest.mark.parametrize(
    "wrapped",
    [
        "```json\n{body}\n```",
        "```JSON\n{body}\n```",
        "```\n{body}\n```",
        "Here is your itinerary:\n{body}\nEnjoy!",
        "  \n{body}\n  ",
    ],
)
def test_parse_noisy_or_fenced_json(wrapped):
    text = wrapped.replace("{body}", json.dumps(itinerary()))
    assert parse_json_object(text) == itinerary()


@pytest.mark.parametrize("bad", ["", "not json at all", "{broken", "[1, 2, 3]", '"just a string"', "```json\n```"])
def test_parse_invalid_json_raises_clean_502(bad):
    with pytest.raises(LLMServiceError) as exc:
        parse_json_object(bad)
    assert exc.value.status_code == 502


def test_valid_itinerary_passes_validation():
    result = parse_and_validate_itinerary(json.dumps(itinerary(3)), expected_days=3, pace="balanced")
    assert len(result.days) == 3
    assert [a.sort_order for a in result.days[0].activities] == [0, 1, 2]


def test_fenced_itinerary_passes_validation():
    text = "```json\n" + json.dumps(itinerary(2)) + "\n```"
    result = parse_and_validate_itinerary(text, expected_days=2, pace="balanced")
    assert result.days[1].day_number == 2


def test_client_complete_json_end_to_end():
    client, recorder, _ = make_client(ok("```json\n" + json.dumps(itinerary()) + "\n```"))
    assert client.complete_json(MESSAGES) == itinerary()
    sent = json.loads(recorder.requests[0].content)
    assert sent["model"] == "test-model"
    assert sent["response_format"] == {"type": "json_object"}
    assert recorder.requests[0].headers["Authorization"] == f"Bearer {SECRET_KEY}"


# ---------------------------------------------------------------------------
# 2) Rejection / repair of invalid itineraries
# ---------------------------------------------------------------------------


def expect_invalid(payload, **kwargs) -> ItineraryValidationError:
    with pytest.raises(ItineraryValidationError) as exc:
        parse_and_validate_itinerary(payload, **kwargs)
    assert exc.value.status_code == 502
    return exc.value


def test_missing_days_key_is_rejected():
    expect_invalid({"itinerary": []})


def test_empty_days_is_rejected():
    expect_invalid({"days": []})


def test_wrong_day_count_is_rejected():
    err = expect_invalid(itinerary(2), expected_days=3, pace="balanced")
    assert any("expected 3 day(s), got 2" in e for e in err.errors)


def test_non_sequential_day_numbers_are_rejected():
    data = itinerary(2)
    data["days"][1]["day_number"] = 5
    expect_invalid(data, expected_days=2)


@pytest.mark.parametrize("cost", [-1, -0.01, "-20"])
def test_negative_cost_is_rejected(cost):
    data = itinerary(1)
    data["days"][0]["activities"][0]["cost"] = cost
    expect_invalid(data)


def test_non_numeric_cost_is_rejected():
    data = itinerary(1)
    data["days"][0]["activities"][0]["cost"] = "expensive"
    expect_invalid(data)


def test_missing_period_is_rejected():
    data = itinerary(1)
    del data["days"][0]["activities"][0]["period"]
    expect_invalid(data)


@pytest.mark.parametrize("period", ["Night", "Noon", "", 3])
def test_invalid_period_is_rejected(period):
    data = itinerary(1)
    data["days"][0]["activities"][0]["period"] = period
    expect_invalid(data)


def test_day_without_activities_is_rejected():
    data = itinerary(1)
    data["days"][0]["activities"] = []
    expect_invalid(data)


def test_out_of_order_periods_are_rejected():
    data = itinerary(1)
    data["days"][0]["activities"].reverse()
    expect_invalid(data)


def test_wrong_activity_count_for_pace_is_rejected():
    expect_invalid(itinerary(1), expected_days=1, pace="relaxed")  # 3 activities, relaxed needs 2


def test_day_without_food_is_rejected():
    data = itinerary(1)
    data["days"][0]["activities"][1]["category"] = "Attractions & Activities"
    expect_invalid(data)


def test_invalid_category_is_repaired_to_miscellaneous():
    data = itinerary(1)
    data["days"][0]["activities"][0]["category"] = "Flights"
    result = parse_and_validate_itinerary(data)
    assert result.days[0].activities[0].category == "Miscellaneous"


def test_category_and_period_case_is_repaired():
    data = itinerary(1)
    data["days"][0]["activities"][0]["period"] = " morning "
    data["days"][0]["activities"][1]["category"] = "food"
    result = parse_and_validate_itinerary(data)
    assert result.days[0].activities[0].period == "Morning"
    assert result.days[0].activities[1].category == "Food"


def test_cost_string_is_coerced_and_rounded():
    data = itinerary(1)
    data["days"][0]["activities"][0]["cost"] = "12.5"
    data["days"][0]["activities"][1]["cost"] = 9.999
    result = parse_and_validate_itinerary(data)
    assert result.days[0].activities[0].cost == 12.5
    assert result.days[0].activities[1].cost == 10.0


def test_error_detail_lists_reasons():
    err = expect_invalid({"days": [{"day_number": 1, "title": "x", "activities": [activity(cost=-5)]}]})
    assert "invalid itinerary" in err.detail
    assert err.errors


# ---------------------------------------------------------------------------
# 3) HTTP timeouts, 429 rate limits and 5xx outages
# ---------------------------------------------------------------------------


def test_timeout_is_retried_then_succeeds():
    client, recorder, sleeps = make_client(httpx.ReadTimeout("slow"), ok('{"days": []}'))
    assert client.complete(MESSAGES) == '{"days": []}'
    assert len(recorder.requests) == 2
    assert len(sleeps) == 1


def test_persistent_timeout_returns_504():
    client, recorder, sleeps = make_client(httpx.ReadTimeout("slow"))
    with pytest.raises(LLMTimeoutError) as exc:
        client.complete(MESSAGES)
    assert exc.value.status_code == 504
    assert len(recorder.requests) == 3  # 1 attempt + 2 retries
    assert len(sleeps) == 2


def test_rate_limit_honours_retry_after_then_succeeds():
    client, recorder, sleeps = make_client(
        httpx.Response(429, headers={"Retry-After": "3"}, json={"error": "rate limited"}),
        ok('{"days": []}'),
    )
    client.complete(MESSAGES)
    assert sleeps == [3.0]
    assert len(recorder.requests) == 2


def test_retry_after_is_capped():
    client, _, sleeps = make_client(
        httpx.Response(429, headers={"Retry-After": "600"}), ok('{"days": []}')
    )
    client.complete(MESSAGES)
    assert sleeps[0] <= 8.0


@pytest.mark.parametrize("code", [429, 500, 502, 503])
def test_persistent_upstream_failure_returns_502(code):
    client, recorder, _ = make_client(httpx.Response(code, json={"error": "down"}))
    with pytest.raises(LLMServiceError) as exc:
        client.complete(MESSAGES)
    assert exc.value.status_code == 502
    assert len(recorder.requests) == 3


def test_backoff_grows_between_retries():
    client, _, sleeps = make_client(httpx.Response(503))
    with pytest.raises(LLMServiceError):
        client.complete(MESSAGES)
    assert len(sleeps) == 2
    assert sleeps[1] > sleeps[0]


@pytest.mark.parametrize("code", [400, 404, 422])
def test_non_retryable_errors_fail_fast(code):
    client, recorder, sleeps = make_client(httpx.Response(code))
    with pytest.raises(LLMServiceError):
        client.complete(MESSAGES)
    assert len(recorder.requests) == 1
    assert sleeps == []


@pytest.mark.parametrize("code", [401, 403])
def test_auth_errors_fail_fast(code):
    client, recorder, _ = make_client(httpx.Response(code))
    with pytest.raises(LLMServiceError) as exc:
        client.complete(MESSAGES)
    assert len(recorder.requests) == 1
    assert "credentials" in exc.value.detail


def test_connection_error_returns_502():
    client, _, _ = make_client(httpx.ConnectError("refused"))
    with pytest.raises(LLMServiceError) as exc:
        client.complete(MESSAGES)
    assert exc.value.status_code == 502


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json=chat_response("   ")),
        httpx.Response(200, content=b"<html>not json</html>"),
    ],
)
def test_malformed_provider_payload_returns_502(response):
    client, _, _ = make_client(response)
    with pytest.raises(LLMServiceError) as exc:
        client.complete(MESSAGES)
    assert exc.value.status_code == 502


def test_missing_configuration_returns_502():
    with pytest.raises(LLMNotConfiguredError) as exc:
        OpenAICompatibleClient("", "model")
    assert exc.value.status_code == 502
    with pytest.raises(LLMNotConfiguredError):
        OpenAICompatibleClient("key", "")


# --- The API key never leaks ------------------------------------------------


def test_key_not_in_repr():
    client, _, _ = make_client(ok("{}"))
    assert SECRET_KEY not in repr(client)
    assert SECRET_KEY not in str(client)


@pytest.mark.parametrize(
    "step",
    [
        httpx.Response(500, json={"error": f"bad key {SECRET_KEY}"}),
        httpx.Response(401, json={"error": f"invalid api key {SECRET_KEY}"}),
        httpx.ReadTimeout(f"timeout using {SECRET_KEY}"),
        httpx.ConnectError(f"connect failed {SECRET_KEY}"),
    ],
)
def test_key_and_provider_body_not_in_error_or_logs(step, caplog):
    client, _, _ = make_client(step)
    with caplog.at_level(logging.DEBUG, logger="app.services.llm_client"):
        with pytest.raises((LLMServiceError, LLMTimeoutError)) as exc:
            client.complete(MESSAGES)
    assert SECRET_KEY not in str(exc.value.detail)
    assert SECRET_KEY not in caplog.text
    assert exc.value.__cause__ is None or SECRET_KEY not in str(exc.value.__cause__)


# --- Through a FastAPI route: clean JSON errors, never an unhandled 500 ------


def _app_with_llm(llm: LLMClient) -> TestClient:
    app = FastAPI()

    @app.post("/generate")
    def generate(client: LLMClient = Depends(get_llm_client)):
        data = client.complete_json(MESSAGES)
        return parse_and_validate_itinerary(data, expected_days=2, pace="balanced").model_dump()

    app.dependency_overrides[get_llm_client] = lambda: llm
    return TestClient(app, raise_server_exceptions=False)


def test_route_success_with_fake_client():
    response = _app_with_llm(FakeLLMClient(itinerary(2))).post("/generate")
    assert response.status_code == 200
    assert len(response.json()["days"]) == 2


@pytest.mark.parametrize(
    "steps,expected",
    [
        ((httpx.ReadTimeout("slow"),), 504),
        ((httpx.Response(429),), 502),
        ((httpx.Response(503),), 502),
        ((httpx.Response(401, json={"error": SECRET_KEY}),), 502),
        ((ok("I cannot help with that."),), 502),
        ((ok(json.dumps(itinerary(1))),), 502),  # wrong day count
    ],
)
def test_route_failures_return_clean_json_errors(steps, expected):
    client, _, _ = make_client(*steps)
    response = _app_with_llm(client).post("/generate")
    assert response.status_code == expected
    body = response.json()
    assert set(body) == {"detail"}
    assert SECRET_KEY not in response.text
    assert "Traceback" not in response.text


def test_fake_client_records_calls_and_replays_sequence():
    fake = FakeLLMClient(["not json", itinerary(1)])
    with pytest.raises(LLMServiceError):
        fake.complete_json(MESSAGES)
    assert fake.complete_json(MESSAGES) == itinerary(1)
    assert len(fake.calls) == 2


# ---------------------------------------------------------------------------
# Optional LLM settings are read from `.env` (LLM_BASE_URL / timeout / retries)
# ---------------------------------------------------------------------------


def test_settings_read_optional_llm_values_from_env_file(tmp_path, monkeypatch) -> None:
    from app.core.config import Settings

    for name in ("LLM_BASE_URL", "LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES"):
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SECRET_KEY=" + "x" * 40 + "\n"
        "LLM_BASE_URL=http://127.0.0.1:11434/v1\n"
        "LLM_TIMEOUT_SECONDS=120\n"
        "LLM_MAX_RETRIES=0\n",
        encoding="utf-8",
    )

    loaded = Settings(_env_file=env_file)

    assert loaded.LLM_BASE_URL == "http://127.0.0.1:11434/v1"
    assert loaded.LLM_TIMEOUT_SECONDS == 120.0
    assert loaded.LLM_MAX_RETRIES == 0


def test_get_llm_client_uses_configured_base_url_timeout_and_retries(monkeypatch) -> None:
    from app.services import llm_client as module

    monkeypatch.setattr(module.settings, "LLM_API_KEY", "test-key")
    monkeypatch.setattr(module.settings, "LLM_MODEL", "test-model")
    monkeypatch.setattr(module.settings, "LLM_BASE_URL", "http://127.0.0.1:11434/v1/")
    monkeypatch.setattr(module.settings, "LLM_TIMEOUT_SECONDS", 120.0)
    monkeypatch.setattr(module.settings, "LLM_MAX_RETRIES", 0)

    client = module.get_llm_client()

    assert isinstance(client, module.OpenAICompatibleClient)
    assert client.base_url == "http://127.0.0.1:11434/v1"
    assert client.timeout == 120.0
    assert client.max_retries == 0
