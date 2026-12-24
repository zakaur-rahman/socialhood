"""The Help box's request (C-237)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from socialhood.schemas.common import RequestModel


class HelpMessage(RequestModel):
    kind: Literal["question", "problem", "idea"]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    page: str = Field(default="", max_length=300)  # the path they were on, without its query
