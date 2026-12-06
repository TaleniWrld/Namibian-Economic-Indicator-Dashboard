"""Validated typed schemas for source-linked economic indicators."""
from dataclasses import asdict, dataclass
from datetime import date, datetime
import math
import re
from typing import Any, Optional
from urllib.parse import urlparse

_PERIOD = re.compile(r"^(?:\d{4}|\d{4}-(?:0[1-9]|1[0-2])|\d{4}-Q[1-4])$")


def _is_http_url(value: Optional[str]) -> bool:
    if value is None:
        return True
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


@dataclass(frozen=True)
class Observation:
    period: str
    value: float
    unit: str
    revision: Optional[str] = None
    geography: Optional[str] = None
    geography_code: Optional[str] = None
    geography_type: Optional[str] = None
    zone: Optional[str] = None
    sex: Optional[str] = None
    area: Optional[str] = None
    age_group: Optional[str] = None
    sector: Optional[str] = None
    component: Optional[str] = None
    source_status: Optional[str] = None
    source_note: Optional[str] = None
    approved_on: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.period, str) or not _PERIOD.fullmatch(self.period):
            raise ValueError("Observation period must be YYYY, YYYY-MM, or YYYY-Qn")
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)) or not math.isfinite(float(self.value)):
            raise ValueError("Observation value must be a finite number")
        if not isinstance(self.unit, str) or not self.unit.strip():
            raise ValueError("Observation unit must be a non-empty string")
        object.__setattr__(self, "value", float(self.value))
        if self.approved_on is not None:
            try:
                date.fromisoformat(self.approved_on)
            except (TypeError, ValueError):
                raise ValueError("Observation approval date must be YYYY-MM-DD") from None


@dataclass(frozen=True)
class Indicator:
    id: str
    name: str
    source: str
    source_url: str
    unit: str
    observations: tuple[Observation, ...]
    retrieved_at: str
    status: str = "verified"
    download_url: Optional[str] = None
    release_url: Optional[str] = None
    release_date: Optional[str] = None
    reference_period: Optional[str] = None
    frequency: Optional[str] = None
    description: Optional[str] = None
    methodology: Optional[str] = None
    comparability_note: Optional[str] = None
    revision_note: Optional[str] = None

    def __post_init__(self):
        if not all(isinstance(value, str) and value.strip() for value in (self.id, self.name, self.source, self.unit)):
            raise ValueError("Indicator id, name, source, and unit are required")
        for url in (self.source_url, self.download_url, self.release_url):
            if not _is_http_url(url):
                raise ValueError("Indicator provenance URLs must use HTTP or HTTPS")
        try:
            timestamp = datetime.fromisoformat(self.retrieved_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Indicator retrieval timestamp must be ISO 8601") from None
        if timestamp.tzinfo is None:
            raise ValueError("Indicator retrieval timestamp must include a timezone")
        if not isinstance(self.observations, tuple):
            raise ValueError("Indicator observations must be an immutable tuple")
        seen = set()
        for observation in self.observations:
            if not isinstance(observation, Observation):
                raise ValueError("Indicator observations must use the Observation schema")
            if observation.unit != self.unit:
                raise ValueError("Observation unit does not match indicator unit")
            key = (
                observation.period, observation.geography, observation.geography_code,
                observation.geography_type, observation.zone, observation.sex,
                observation.area, observation.age_group, observation.sector, observation.component,
            )
            if key in seen:
                raise ValueError("Indicator contains a duplicate observation for period and dimensions")
            seen.add(key)
        if self.release_date is not None:
            try:
                date.fromisoformat(self.release_date)
            except (TypeError, ValueError):
                raise ValueError("Indicator release date must be YYYY-MM-DD") from None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_world_bank(payload: Any, *, retrieved_at: str) -> Indicator:
    """Normalize World Bank v2 data without silently coercing invalid observations."""
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise ValueError("Unexpected World Bank response shape")
    observations = []
    for row in payload[1]:
        if not isinstance(row, dict):
            raise ValueError("Unexpected World Bank observation shape")
        if row.get("value") is None:
            continue
        try:
            observation = Observation(
                period=str(row.get("date", "")),
                value=float(row["value"]),
                unit="%",
                source_status=str(row["obs_status"]) if row.get("obs_status") not in (None, "") else None,
            )
        except (TypeError, ValueError):
            raise ValueError("World Bank observation failed period/value validation") from None
        observations.append(observation)
    observations.sort(key=lambda observation: observation.period)
    return Indicator(
        id="gdp-growth", name="GDP growth (annual %)", source="World Bank",
        source_url="https://data.worldbank.org/indicator/NY.GDP.MKTP.KD.ZG?locations=NA",
        download_url="https://api.worldbank.org/v2/country/NAM/indicator/NY.GDP.MKTP.KD.ZG?format=json&per_page=100",
        unit="%", observations=tuple(observations), retrieved_at=retrieved_at,
        status="verified" if observations else "empty", frequency="annual",
        description="GDP growth at market prices, based on constant local currency.",
        methodology="World Bank indicator NY.GDP.MKTP.KD.ZG; annual percent change.",
    )
