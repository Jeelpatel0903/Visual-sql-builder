"""Database-neutral metadata-provider contract."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import pyodbc


class CatalogChangedError(RuntimeError):
    """Raised when DDL changes while a snapshot is being collected."""


@dataclass(frozen=True)
class ProviderContext:
    provider: str
    server_name: str
    database_name: str
    database_id: int
    scope_key: str
    permission_fingerprint: str
    databases: list[str]
    schemas: list[str]
    capabilities: dict[str, Any]
    permissions: dict[str, bool]
    warnings: list[str]


class MetadataProvider(Protocol):
    """Provider boundary for identity/capabilities, normalized metadata and safe SQL dialect behavior."""
    name: str

    def context(self, conn: pyodbc.Connection) -> ProviderContext: ...

    def collect_snapshot(
        self, conn: pyodbc.Connection, context: ProviderContext
    ) -> dict[str, Any]: ...

    def catalog_stamp(self, conn: pyodbc.Connection) -> str: ...

    def profile_column(
        self,
        conn: pyodbc.Connection,
        object_row: dict[str, Any],
        column_row: dict[str, Any],
        include_samples: bool,
    ) -> dict[str, Any]: ...

    def validate_relationship(
        self,
        conn: pyodbc.Connection,
        source_object: dict[str, Any],
        target_object: dict[str, Any],
        relationship: dict[str, Any],
    ) -> dict[str, Any]: ...

    def quote_identifier(self, identifier: str) -> str: ...

    def qualified_object(self, object_row: dict[str, Any]) -> str: ...

    def generate_select_sql(self, object_row: dict[str, Any], max_rows: int) -> str: ...
