from typing import Literal

from pydantic import BaseModel, Field


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class DocumentPatch(BaseModel):
    unit: Literal["one", "thousand", "lakh", "million", "crore", "billion"]


class CellPatch(BaseModel):
    """Either type a corrected figure (as printed on the page), confirm the one shown, or undo."""

    value: str | None = None
    confirm: bool = False
    reset: bool = False


class RowPatch(BaseModel):
    item_code: str | None


class FocusIn(BaseModel):
    """What the reader was looking at when they asked."""

    kind: Literal["ratio", "figure", "screen", "concept", "flag", "health", "flags", "claims", "topic", "scenario"]
    code: str | None = Field(default=None, max_length=40)
    year: int | None = None


class ScenarioIn(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    changes: dict[str, float] = Field(max_length=20)


class WhatIfIn(BaseModel):
    scope: str | None = None
    scenarios: list[ScenarioIn] = Field(max_length=5)


class SolveIn(BaseModel):
    scope: str | None = None
    lever: str = Field(max_length=40)
    row: str = Field(max_length=40)
    target: float
    below: bool = True
    side: Literal[-1, 0, 1] = 0


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    scope: str | None = None
    focus: FocusIn | None = None
    use_ai: bool = True
