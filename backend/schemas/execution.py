from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Area(StrEnum):
    READING = "reading"
    SHELTER = "shelter"
    FOOD = "food"
    TRANSPORT = "transport"
    MEDICAL = "medical"
    BUDGET = "budget"
    SHIFTS = "shifts"


class InputInspection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["english", "roman_urdu", "mixed", "other", "unclear"]


class RunResult(BaseModel):
    run_id: int
    kind: Literal["initial", "update"]
    message_id: int
    status: Literal["completed", "failed"]
    inspection: InputInspection | None = None
    source_count: int = 0
    accepted_facts: int = 0
    active_constraints: int = 0
    affected_areas: list[Area] = []
    rejected: int = 0
    plan_version: int | None = None
    outcome: Literal['processed', 'duplicate', 'no_change', 'updated', 'rejected', 'partially_accepted'] | None = None
    differences: dict = {}
    warnings: list[str] = []
    error_code: Literal["invalid_input", "model_unconfigured", "model_error", "deadline", "cancelled", "persistence"] | None = None
    error: str | None = None
