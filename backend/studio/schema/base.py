"""Shared schema primitives."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Ms = Annotated[int, Field(ge=0, description="integer milliseconds")]
Color = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")]
Unit = Annotated[float, Field(ge=0.0, le=1.0)]
Id = Annotated[str, Field(min_length=1, max_length=128)]
# game | my_mic | voice_chat | music | ignore | player:<id>
AudioLabel = Annotated[
    str, Field(pattern=r"^(game|my_mic|voice_chat|music|ignore|player:[A-Za-z0-9_-]{1,64})$")
]


class Strict(BaseModel):
    """All schema objects reject unknown keys so typos in project.json fail loudly."""

    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, json_schema_serialization_defaults_required=True
    )
