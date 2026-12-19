from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SANTA_START_MIN = date(2026, 12, 18)
SANTA_START_MAX = date(2026, 12, 25)


class Persona(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    type_group: str
    ontology_type: str
    sim: bool
    demo: bool
    source: str = "hillink/persona_library.json"
    p_id: Optional[str] = None
    no: Optional[str] = None
    display_id: Optional[str] = None
    name: str
    description: Optional[str] = None

class Product(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    label: str
    building: str
    price_krw: int
    source: str
    runnable: bool
    includes: tuple[str, ...] = ()


class GraphNode(BaseModel):
    id: str
    kind: str
    label: str
    attrs: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    src: str
    dst: str
    kind: str
    attrs: dict[str, Any] = Field(default_factory=dict)


class AmountProvenance(BaseModel):
    """Money value with explicit certainty and source."""

    model_config = ConfigDict(frozen=True)

    value_krw: Optional[int] = Field(default=None, ge=0)
    status: Literal["actual", "estimated", "reported", "zero", "unknown"] = "unknown"
    source: Optional[str] = None

    @model_validator(mode="after")
    def validate_amount_status(self) -> "AmountProvenance":
        if self.status == "unknown" and self.value_krw is not None:
            raise ValueError("unknown amount must have value_krw=None")

        if self.status == "zero" and self.value_krw != 0:
            raise ValueError("zero amount must have value_krw=0")

        if self.status in ("actual", "estimated", "reported") and self.value_krw is None:
            raise ValueError(
                f"{self.status} amount requires value_krw"
            )

        if self.status in ("actual", "estimated", "reported") and self.value_krw == 0:
            raise ValueError(
                "Use status='zero' for a confirmed zero amount"
            )

        return self


class CanonicalEvent(BaseModel):
    """Normalized event shared by Walkerhill Core Engine modules."""

    model_config = ConfigDict(frozen=True)

    event_id: str
    persona_id: str

    branch: Literal["current", "baseline", "standalone"] = "standalone"

    start_time: Optional[str] = None
    end_time: Optional[str] = None

    action: Optional[str] = None
    venue_id: Optional[str] = None
    domain: Optional[str] = None

    amount: AmountProvenance = Field(
        default_factory=AmountProvenance
    )

    source: Optional[str] = None
    raw_index: Optional[int] = Field(default=None, ge=0)

    metadata: dict[str, Any] = Field(default_factory=dict)


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="2026 Christmas package simulation", min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=4000)
    persona_ids: list[str] = Field(default_factory=list, max_length=11)
    package_id: str = "SANTA_PKG_2026_GRAND_HYVAA_JOULUA"
    start_date: date = date(2026, 12, 18)
    duration: Literal["stay_1"] = "stay_1"
    building: Literal["GRAND", "VISTA", "DOUGLAS"] = "GRAND"
    party_size: int = 3
    adult_count: int = 2
    child_age_months: int = 60
    visit_purpose: Literal[
        "family_time",
        "anniversary",
        "dining",
        "rest",
        "event",
        "business",
        "wellness",
    ] = "family_time"
    seed: int = Field(default=0, ge=0, le=9999)
    judgment_mode: Literal["rules", "llm_pilot"] = "rules"
    include_ledger: bool = True
    event_enabled: bool = True

    @field_validator("persona_ids")
    @classmethod
    def unique_persona_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("persona_ids must be unique")
        return value

    @field_validator("start_date")
    @classmethod
    def santa_date_range(cls, value: date) -> date:
        if not SANTA_START_MIN <= value <= SANTA_START_MAX:
            raise ValueError("start_date must be within the official Santa 2026 period (2026-12-18..2026-12-25)")
        return value

    @field_validator("party_size")
    @classmethod
    def party_size_range(cls, value: int) -> int:
        if value not in (1, 2, 3):
            raise ValueError("party_size must be 1, 2, or 3")
        return value

    @field_validator("adult_count")
    @classmethod
    def adult_count_range(cls, value: int) -> int:
        if value not in (1, 2):
            raise ValueError("adult_count must be 1 or 2")
        return value

    @field_validator("child_age_months")
    @classmethod
    def child_age(cls, value: int) -> int:
        if not 0 <= value <= 215:
            raise ValueError("child_age_months must be 0..215")
        return value

    @model_validator(mode="after")
    def party_consistency(self) -> "ScenarioRequest":
        if self.event_enabled:
            if self.party_size not in (2, 3):
                raise ValueError("Santa 2026 event simulation requires party_size=2 or 3")
            if self.adult_count != 2:
                raise ValueError("Santa 2026 event simulation requires adult_count=2")
        child_count = 1 if self.child_age_months > 0 else 0
        if self.party_size != self.adult_count + child_count:
            raise ValueError("party_size must equal adult_count plus children")
        return self


class AutonomyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona_ids: list[str] = Field(min_length=1, max_length=11)
    mode: Literal["one", "many"] = "one"
    engine: Literal["hillink", "llm_react", "llm_react_hillink"] = "hillink"
    prompt: str = Field(
        default=(
            "Simulate one independent Walkerhill autonomy day for each persona. "
            "Use only supplied persona and hotel-graph facts; do not invent availability or prices."
        ),
        min_length=1,
        max_length=4000,
    )
    intervention: Literal[
        "none",
        "wine_fair_1300",
        "pool_check",
        "pizzahill_full",
    ] = "none"
    compare: bool = False
    seed: int = Field(default=0, ge=0, le=9999)

    @field_validator("persona_ids")
    @classmethod
    def unique_autonomy_persona_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("persona_ids must be unique")
        return value

    @model_validator(mode="after")
    def mode_matches_selection(self) -> "AutonomyRequest":
        if self.mode == "one" and len(self.persona_ids) != 1:
            raise ValueError("mode=one requires exactly one persona")
        if self.mode == "many" and len(self.persona_ids) < 2:
            raise ValueError("mode=many requires at least two personas")
        if self.engine == "llm_react_hillink" and self.compare:
            raise ValueError("llm_react_hillink does not support compare=True")
        return self


class SimulationRecord(BaseModel):
    id: str
    status: Literal["running", "completed", "failed"]
    request: ScenarioRequest
    hillink_request: dict[str, Any]
    hillink_response: Optional[dict[str, Any]] = None
    report_markdown: Optional[str] = None
    report_source: Optional[Literal["llm", "fallback"]] = None
    report_model: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class InterpretationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["ko", "en"] = "ko"
    translate_ontology: bool = True


class PersonaReading(BaseModel):
    persona_id: str
    ontology_type: str
    ontology_label: str
    interpretation: str


class Interpretation(BaseModel):
    simulation_id: str
    generated_at: datetime
    source: Literal["llm", "fallback"]
    model: Optional[str] = None
    language: Literal["ko", "en"]
    ontology_translation: bool
    summary: str
    persona_readings: list[PersonaReading] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    next_validation: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
