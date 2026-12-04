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
    error_code: Literal["invalid_input", "model_unconfigured", "model_error", "deadline", "cancelled"] | None = None
    error: str | None = None
