"""Itinerary JSON parser, schema validator, and schedule sanity checker (Issue #19)."""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.core.constants import CATEGORIES, PACES, PERIODS, PERIOD_ORDER
from app.services.llm_client import LLMServiceError, parse_json_object
from app.services.prompts import ACTIVITY_COUNT_BY_PACE


class ItineraryValidationError(LLMServiceError):
    """Raised when LLM output fails JSON schema or schedule sanity validation (HTTP 502)."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        self.errors = errors or []
        detail = f"The AI service returned an invalid itinerary: {message}"
        if self.errors:
            detail = f"{detail} ({'; '.join(self.errors[:3])})"
        super().__init__(detail=detail)


class ValidatedActivity(BaseModel):
    period: str
    title: str = Field(..., min_length=1, max_length=150)
    description: str = Field(default="", max_length=1000)
    category: str
    cost: float = Field(default=0.0, ge=0.0, le=9999999999.99)
    location: str = Field(default="", max_length=200)
    sort_order: int = Field(default=0, ge=0)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("description", "location", mode="before")
    @classmethod
    def clean_optional_text(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("period", mode="before")
    @classmethod
    def validate_period(cls, v: Any) -> str:
        if not isinstance(v, str):
            raise ValueError("period must be a string")
        normalized = v.strip().capitalize()
        if normalized not in PERIODS:
            raise ValueError(f"period must be one of {PERIODS}, got '{v}'")
        return normalized

    @field_validator("category", mode="before")
    @classmethod
    def normalize_category(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            return "Miscellaneous"
        cleaned = v.strip()
        for valid in CATEGORIES:
            if cleaned.lower() == valid.lower():
                return valid
        return "Miscellaneous"

    @field_validator("cost", mode="before")
    @classmethod
    def validate_cost(cls, v: Any) -> float:
        try:
            amount = round(float(v), 2)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"cost must be numeric, got '{v}'") from exc
        if amount < 0:
            raise ValueError("cost cannot be negative")
        return amount


class ValidatedDay(BaseModel):
    day_number: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=150)
    activities: list[ValidatedActivity] = Field(..., min_length=1)

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip()
        return v


class ValidatedItinerary(BaseModel):
    days: list[ValidatedDay] = Field(..., min_length=1)


def _check_pace_rules(day: ValidatedDay, pace: str) -> list[str]:
    """Verify activity count and period distribution for the requested pace."""
    issues: list[str] = []
    min_act, max_act = ACTIVITY_COUNT_BY_PACE.get(pace, (1, 10))
    count = len(day.activities)

    if not (min_act <= count <= max_act):
        issues.append(
            f"Day {day.day_number}: expected {min_act}..{max_act} activities for '{pace}' pace, got {count}"
        )

    periods = [act.period for act in day.activities]
    if pace == "balanced" and count == 3:
        if periods != ["Morning", "Afternoon", "Evening"]:
            issues.append(
                f"Day {day.day_number}: 'balanced' pace requires Morning, Afternoon, Evening once each"
            )
    elif pace == "fast":
        missing = [p for p in PERIODS if p not in periods]
        if missing:
            issues.append(
                f"Day {day.day_number}: 'fast' pace missing required period(s): {', '.join(missing)}"
            )
        if periods.count("Morning") > 2 or periods.count("Afternoon") > 2:
            issues.append(
                f"Day {day.day_number}: 'fast' pace allows at most 2 Morning and 2 Afternoon activities"
            )

    return issues


def _run_schedule_sanity_checks(
    itinerary: ValidatedItinerary,
    *,
    expected_days: int | None = None,
    pace: str | None = None,
    require_food: bool = True,
) -> list[str]:
    """Validate day sequence, chronological period ordering, pace counts, and food presence."""
    issues: list[str] = []

    if expected_days is not None and len(itinerary.days) != expected_days:
        issues.append(
            f"expected {expected_days} day(s), got {len(itinerary.days)}"
        )

    normalized_pace = pace if pace in PACES else None

    for idx, day in enumerate(itinerary.days, start=1):
        if day.day_number != idx:
            issues.append(f"day at position {idx} has day_number={day.day_number}")

        last_rank = -1
        for act in day.activities:
            rank = PERIOD_ORDER[act.period]
            if rank < last_rank:
                issues.append(
                    f"Day {day.day_number}: activity '{act.title}' ({act.period}) is out of chronological order"
                )
            last_rank = rank

        for sort_idx, act in enumerate(day.activities):
            act.sort_order = sort_idx

        if normalized_pace:
            issues.extend(_check_pace_rules(day, normalized_pace))

        if require_food and not any(act.category == "Food" for act in day.activities):
            issues.append(f"Day {day.day_number}: missing at least one 'Food' activity")

    return issues


def parse_and_validate_itinerary(
    raw_output: str | Mapping[str, Any],
    *,
    expected_days: int | None = None,
    pace: str | None = None,
    require_food: bool = True,
) -> ValidatedItinerary:
    """Parse raw LLM text (or dict), validate schema, and run schedule sanity checks."""
    if isinstance(raw_output, str):
        payload = parse_json_object(raw_output)
    elif isinstance(raw_output, Mapping):
        payload = dict(raw_output)
    else:
        raise ItineraryValidationError("Unsupported LLM output type.")

    try:
        validated = ValidatedItinerary.model_validate(payload)
    except ValidationError as exc:
        formatted = [
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
            for err in exc.errors()
        ]
        raise ItineraryValidationError("Schema validation failed", errors=formatted) from exc

    sanity_issues = _run_schedule_sanity_checks(
        validated,
        expected_days=expected_days,
        pace=pace,
        require_food=require_food,
    )
    if sanity_issues:
        raise ItineraryValidationError("Schedule sanity check failed", errors=sanity_issues)

    return validated