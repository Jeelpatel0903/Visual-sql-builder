"""Canonical database scope contracts shared by roadmap capabilities."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


Environment = Literal[
    "development", "test", "staging", "production", "unclassified"
]


class StrictScopeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScopeBinding(StrictScopeModel):
    installation_id: str
    principal_key: str
    server_key: str
    database_key: str
    server_name: str
    database_name: str
    permission_fingerprint: str | None = None
    catalog_stamp: str | None = None
    environment: Environment
