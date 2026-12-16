from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Coordinates(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: UUID
    operation: Literal["sum", "min", "max", "difference"]
    column: str = Field(min_length=1, max_length=128)
    rows: list[int] = Field(default_factory=list, max_length=500)

    @field_validator("rows")
    @classmethod
    def row_numbers(cls, rows):
        if any(i < 1 or i > 50000 for i in rows) or len(rows) != len(set(rows)):
            raise ValueError("Provide distinct data-row numbers starting at one")
        return rows

    @model_validator(mode="after")
    def difference_pair(self):
        if self.operation == "difference" and len(self.rows) != 2:
            raise ValueError("Select two rows for first minus second")
        return self


class ResearchInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["chat", "research"] = "chat"
    search_library: bool = False
    recall_memory: bool = False
    allow_web: bool = False
    public_query: str | None = Field(default=None, min_length=2, max_length=250)
    weather: Coordinates | None = None
    csv: Calculation | None = None

    @model_validator(mode="after")
    def require_permission(self):
        if (self.public_query or self.weather) and not self.allow_web:
            raise ValueError("Live tools require explicit web permission")
        return self
