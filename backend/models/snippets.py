"""Strict encrypted personal-snippet contracts for Daily Workspace V3."""
from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictSnippetModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _display_text(value: str, *, label: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{label} cannot be blank.")
    if any(unicodedata.category(character) == "Cc" for character in normalized):
        raise ValueError(f"{label} cannot contain control characters.")
    return normalized


class SnippetPlaceholder(StrictSnippetModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    order: int = Field(ge=1, le=100)
    default: str = Field(default="", max_length=10_000)
    choices: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("choices")
    @classmethod
    def unique_choices(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Snippet placeholder choices must be unique.")
        return value


class SnippetPayload(StrictSnippetModel):
    payload_version: Literal[1] = 1
    source: str = Field(min_length=1, max_length=500_000)
    placeholders: list[SnippetPlaceholder] = Field(
        default_factory=list, max_length=100
    )
    selected_text_placeholder: str | None = Field(
        default=None, max_length=64
    )
    final_cursor_marker: str = Field(default="$0", max_length=16)

    @model_validator(mode="after")
    def validate_placeholders(self) -> "SnippetPayload":
        names = [item.name.casefold() for item in self.placeholders]
        if len(names) != len(set(names)):
            raise ValueError("Snippet placeholder names must be unique.")
        orders = [item.order for item in self.placeholders]
        if len(orders) != len(set(orders)):
            raise ValueError("Snippet placeholder order values must be unique.")
        if (
            self.selected_text_placeholder
            and self.selected_text_placeholder.casefold() not in set(names)
        ):
            raise ValueError(
                "The selected-text placeholder must name a defined placeholder."
            )
        return self


class SnippetCreate(StrictSnippetModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1_000)
    payload: SnippetPayload

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _display_text(value, label="Snippet name")


class SnippetUpdate(SnippetCreate):
    expected_revision: int = Field(ge=1)


class SnippetSummary(StrictSnippetModel):
    id: str
    name: str
    description: str
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class SnippetDetail(SnippetSummary):
    payload: SnippetPayload


class SnippetExport(StrictSnippetModel):
    format_version: Literal[1] = 1
    exported_at: datetime
    snippets: list[SnippetCreate] = Field(max_length=500)


class SnippetImport(StrictSnippetModel):
    format_version: Literal[1] = 1
    conflict_mode: Literal["skip", "rename"] = "rename"
    snippets: list[SnippetCreate] = Field(min_length=1, max_length=100)


class SnippetImportResult(StrictSnippetModel):
    created: list[SnippetSummary] = Field(default_factory=list, max_length=100)
    skipped_names: list[str] = Field(default_factory=list, max_length=100)
