"""Read-only Microsoft SQL Server metadata provider."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

import pyodbc

from config import get_settings
from services.schema_explorer.provider import CatalogChangedError, ProviderContext


_ID_NAMESPACE = uuid.UUID("d55f43a8-6488-48c2-94b1-33cc70dbe23b")
_timing_logger = logging.getLogger("uvicorn.error")


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _stable(scope_key: str, kind: str, native: Any) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, f"{scope_key}:{kind}:{native}"))


def _kind(type_code: str) -> str:
    type_code = type_code.strip().upper()
    return {
        "U": "table",
        "V": "view",
        "P": "procedure",
        "PC": "procedure",
        "FN": "function",
        "IF": "function",
        "TF": "function",
        "FS": "function",
        "FT": "function",
        "TR": "trigger",
        "TA": "trigger",
    }.get(type_code, "object")


def _q(identifier: str) -> str:
    """Quote a catalogue-sourced SQL Server identifier."""
    return "[" + identifier.replace("]", "]]" ) + "]"


class SqlServerMetadataProvider:
    name = "sqlserver"

    def quote_identifier(self, identifier: str) -> str:
        return _q(identifier)

    def qualified_object(self, object_row: dict[str, Any]) -> str:
        return f"{_q(str(object_row['schema_name']))}.{_q(str(object_row['name']))}"

    def generate_select_sql(self, object_row: dict[str, Any], max_rows: int) -> str:
        return f"SELECT TOP ({max_rows})\n    *\nFROM {self.qualified_object(object_row)} AS t0;"

    def context(self, conn: pyodbc.Connection) -> ProviderContext:
        cur = conn.cursor()
        row = cur.execute(
            """SELECT
                COALESCE(CONVERT(nvarchar(256), SERVERPROPERTY('ServerName')), @@SERVERNAME),
                DB_NAME(), DB_ID(),
                CONVERT(nvarchar(128), SERVERPROPERTY('ProductVersion')),
                CONVERT(int, SERVERPROPERTY('EngineEdition')),
                SUSER_SNAME(), USER_NAME(),
                COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DEFINITION'), 0),
                COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DATABASE STATE'), 0),
                COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'SELECT'), 0),
                (SELECT create_date FROM sys.databases WHERE database_id = DB_ID()),
                COALESCE(HAS_PERMS_BY_NAME(NULL, 'SERVER', 'VIEW SERVER STATE'), 0),
                COALESCE(HAS_PERMS_BY_NAME(NULL, 'SERVER', 'VIEW SERVER PERFORMANCE STATE'), 0),
                COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DATABASE PERFORMANCE STATE'), 0)"""
        ).fetchone()
        server_name, database_name, database_id = str(row[0]), str(row[1]), int(row[2])
        product_version = str(row[3] or "")
        major = int(product_version.split(".", 1)[0]) if product_version[:1].isdigit() else 0
        engine_edition = int(row[4] or 0)
        login_name, user_name = str(row[5] or ""), str(row[6] or "")
        view_definition, view_state, select_database = bool(row[7]), bool(row[8]), bool(row[9])
        database_created_at = _iso(row[10])
        view_server_state, view_server_performance, view_database_performance = (
            bool(row[11]), bool(row[12]), bool(row[13])
        )

        roles = [
            str(r[0])
            for r in cur.execute(
                """SELECT role_principal.name
                   FROM sys.database_role_members membership
                   JOIN sys.database_principals role_principal
                     ON role_principal.principal_id = membership.role_principal_id
                   JOIN sys.database_principals member_principal
                     ON member_principal.principal_id = membership.member_principal_id
                   WHERE member_principal.name = USER_NAME()
                   ORDER BY role_principal.name"""
            ).fetchall()
        ]
        permission_rows = [
            tuple(str(value) if value is not None else "" for value in permission_row)
            for permission_row in cur.execute(
                """WITH effective_principals AS (
                       SELECT USER_ID() AS principal_id
                       UNION SELECT DATABASE_PRINCIPAL_ID('public')
                       UNION SELECT role_principal_id FROM sys.database_role_members
                             WHERE member_principal_id = USER_ID()
                   )
                   SELECT 'PERMISSION', dp.class, dp.major_id, dp.minor_id, dp.type, dp.state,
                          dp.grantee_principal_id
                   FROM sys.database_permissions dp
                   WHERE dp.grantee_principal_id IN (SELECT principal_id FROM effective_principals)
                   UNION ALL
                   SELECT 'SCHEMA_OWNER', 3, s.schema_id, 0, '', '', s.principal_id
                   FROM sys.schemas s
                   WHERE s.principal_id IN (SELECT principal_id FROM effective_principals)
                   ORDER BY 1, 2, 3, 4, 5, 6, 7"""
            ).fetchall()
        ]
        databases = [
            str(r[0])
            for r in cur.execute(
                """SELECT name FROM sys.databases
                   WHERE state_desc = 'ONLINE' AND HAS_DBACCESS(name) = 1
                   ORDER BY name"""
            ).fetchall()
        ]
        schemas = [
            str(r[0])
            for r in cur.execute(
                """SELECT name FROM sys.schemas
                   WHERE name NOT IN ('sys', 'INFORMATION_SCHEMA')
                   ORDER BY name"""
            ).fetchall()
        ]
        has_sensitivity = False
        try:
            has_sensitivity = bool(
                cur.execute("SELECT CASE WHEN OBJECT_ID('sys.sensitivity_classifications') IS NULL THEN 0 ELSE 1 END").fetchone()[0]
            )
        except pyodbc.Error:
            pass
        settings = get_settings()
        permission_fingerprint = _hash({
            "server": server_name.lower(), "database": database_name.lower(),
            "login": login_name, "user": user_name, "roles": roles,
            "view_definition": view_definition, "view_state": view_state,
            "view_server_state": view_server_state,
            "view_server_performance": view_server_performance,
            "view_database_performance": view_database_performance,
            "select": select_database, "permission_rows": permission_rows,
        })
        scope_key = _hash({
            "provider": self.name, "server": server_name.lower(),
            "database": database_name.lower(), "database_id": database_id,
            "database_created_at": database_created_at,
        })
        performance = view_state or view_server_state or view_server_performance or view_database_performance
        capabilities = {
            "provider": self.name,
            "engine_version": product_version,
            "metadata_read": True,
            "view_definition": view_definition,
            "performance_metadata": performance,
            "sensitivity_classification": has_sensitivity,
            "profiling": settings.schema_explorer_profiling_enabled and select_database,
            "sample_values": settings.schema_explorer_profiling_enabled
                and settings.schema_explorer_sample_values_enabled and select_database,
            "partitions": True,
            "dependencies": True,
            "missing_index_hints": performance,
            "usage_statistics": performance,
            "cross_database": len(databases) > 1,
            "unsupported": [
                "Column-level creation and modification timestamps are not exposed by SQL Server."
            ],
        }
        permissions = {
            "metadata_read": True,
            "select": select_database,
            "profiling": capabilities["profiling"],
            "sample_values": capabilities["sample_values"],
            "performance": performance,
            "export": True,
            "annotate": True,
            "share": settings.schema_explorer_sharing_enabled,
        }
        warnings = []
        if not view_definition:
            warnings.append("VIEW DEFINITION is not granted; definitions and some dependencies may be partial.")
        if not performance:
            warnings.append("A database/server performance-state permission is not granted; performance and usage insights are unavailable.")
        if engine_edition in {5, 8}:
            warnings.append("Azure SQL filters server-level metadata to the current tenant/database context.")
        if major and major < 13:
            warnings.append("Some statistics and sensitivity features require a newer SQL Server version.")
        return ProviderContext(
            provider=self.name,
            server_name=server_name,
            database_name=database_name,
            database_id=database_id,
            scope_key=scope_key,
            permission_fingerprint=permission_fingerprint,
            databases=databases,
            schemas=schemas,
            capabilities=capabilities,
            permissions=permissions,
            warnings=warnings,
        )

    def _catalog_stamp(self, cur: pyodbc.Cursor) -> str:
        row = cur.execute(
            """SELECT COUNT_BIG(*),
                      COALESCE(CONVERT(nvarchar(33), MAX(modify_date), 126), ''),
                      COALESCE(SUM(CONVERT(bigint, object_id)), 0)
               FROM sys.objects WHERE is_ms_shipped = 0"""
        ).fetchone()
        return _hash([int(row[0]), str(row[1]), int(row[2])])

    def catalog_stamp(self, conn: pyodbc.Connection) -> str:
        """Return a cheap DDL-sensitive stamp without collecting a snapshot."""
        cur = conn.cursor()
        try:
            return self._catalog_stamp(cur)
        finally:
            cur.close()

    def collect_snapshot(self, conn: pyodbc.Connection, context: ProviderContext) -> dict[str, Any]:
        cur = conn.cursor()
        settings = get_settings()
        try:
            cur.timeout = settings.schema_explorer_refresh_timeout_seconds
        except (AttributeError, pyodbc.Error):
            pass
        before = self._catalog_stamp(cur)
        snapshot_id = str(uuid.uuid4())
        warnings = list(context.warnings)
        phase_started = time.perf_counter()

        def record_phase(name: str) -> None:
            nonlocal phase_started
            now = time.perf_counter()
            _timing_logger.info(
                "schema_explorer_catalogue_phase scope=%s phase=%s elapsed_ms=%d",
                context.scope_key[:12], name, round((now - phase_started) * 1000),
            )
            phase_started = now

        try:
            object_rows = cur.execute(
                """WITH partition_sizes AS (
                SELECT object_id,
                       SUM(CASE WHEN index_id IN (0,1) THEN row_count ELSE 0 END) AS row_count,
                       SUM(CASE WHEN index_id IN (0,1) THEN used_page_count ELSE 0 END) * 8192 AS data_size,
                       SUM(CASE WHEN index_id > 1 THEN used_page_count ELSE 0 END) * 8192 AS index_size,
                       COUNT(DISTINCT CASE WHEN index_id IN (0,1) THEN partition_number END) AS partition_count
                FROM sys.dm_db_partition_stats GROUP BY object_id
            )
            SELECT o.object_id, o.type, s.name, o.name, o.create_date, o.modify_date,
                   CONVERT(nvarchar(max), ep.value),
                   ps.row_count, ps.data_size, ps.index_size, ps.partition_count,
                   tr.parent_id, COALESCE(tr.is_disabled, 0)
            FROM sys.objects o
            JOIN sys.schemas s ON s.schema_id = o.schema_id
            LEFT JOIN partition_sizes ps ON ps.object_id = o.object_id
            LEFT JOIN sys.triggers tr ON tr.object_id = o.object_id
            LEFT JOIN sys.extended_properties ep ON ep.class = 1
                 AND ep.major_id = o.object_id AND ep.minor_id = 0
                 AND ep.name = N'MS_Description'
            WHERE o.is_ms_shipped = 0
              AND o.type IN ('U','V','P','PC','FN','IF','TF','FS','FT','TR','TA')
                ORDER BY s.name, o.name"""
            ).fetchall()
        except pyodbc.Error:
            warnings.append("Row counts, table sizes, and partition counts are unavailable to this database principal.")
            context.capabilities["partitions"] = False
            object_rows = cur.execute(
                """SELECT o.object_id, o.type, s.name, o.name, o.create_date, o.modify_date,
                          CONVERT(nvarchar(max), ep.value),
                          NULL, NULL, NULL, NULL, tr.parent_id, COALESCE(tr.is_disabled, 0)
                   FROM sys.objects o
                   JOIN sys.schemas s ON s.schema_id = o.schema_id
                   LEFT JOIN sys.triggers tr ON tr.object_id = o.object_id
                   LEFT JOIN sys.extended_properties ep ON ep.class = 1
                        AND ep.major_id = o.object_id AND ep.minor_id = 0
                        AND ep.name = N'MS_Description'
                   WHERE o.is_ms_shipped = 0
                     AND o.type IN ('U','V','P','PC','FN','IF','TF','FS','FT','TR','TA')
                   ORDER BY s.name, o.name"""
            ).fetchall()

        objects: list[dict[str, Any]] = []
        native_to_id: dict[int, str] = {}
        native_generation: dict[int, str] = {}
        object_meta: dict[int, dict[str, Any]] = {}
        for row in object_rows:
            native_id = int(row[0])
            kind = _kind(str(row[1]))
            generation = f"{native_id}:{_iso(row[4])}"
            object_id = _stable(context.scope_key, "object", generation)
            native_to_id[native_id] = object_id
            native_generation[native_id] = generation
            meta = {
                "type_code": str(row[1]), "parent_native_id": int(row[11] or 0),
                "disabled": bool(row[12]), "constraints": [], "indexes": [],
                "triggers": [], "statistics": [], "parameters": [], "module": None,
                "trigger_events": [], "warnings": [],
            }
            object_meta[native_id] = meta
            objects.append({
                "id": object_id, "snapshot_id": snapshot_id, "native_id": native_id,
                "kind": kind, "database_name": context.database_name,
                "schema_name": str(row[2]), "name": str(row[3]),
                "qualified_name": f"{context.database_name}.{row[2]}.{row[3]}",
                "description": str(row[6]) if row[6] is not None else None,
                "created_at": _iso(row[4]), "modified_at": _iso(row[5]),
                "row_count": int(row[7]) if row[7] is not None and kind == "table" else None,
                "data_size_bytes": int(row[8]) if row[8] is not None else None,
                "index_size_bytes": int(row[9]) if row[9] is not None else None,
                "partition_count": int(row[10]) if row[10] is not None else None,
                "metadata_json": "{}", "content_hash": "",
            })

        record_phase("objects")

        if context.capabilities["view_definition"]:
            try:
                module_rows = cur.execute(
                    """SELECT sm.object_id, sm.definition, sm.uses_ansi_nulls,
                              sm.uses_quoted_identifier, sm.is_schema_bound,
                              sm.uses_database_collation, sm.is_recompiled,
                              sm.null_on_null_input, sm.execute_as_principal_id
                       FROM sys.sql_modules sm
                       WHERE sm.object_id IN (SELECT object_id FROM sys.objects WHERE is_ms_shipped = 0)"""
                ).fetchall()
                for row in module_rows:
                    native_id = int(row[0])
                    if native_id in object_meta:
                        object_meta[native_id]["module"] = {
                            "definition": str(row[1]) if row[1] is not None else None,
                            "uses_ansi_nulls": bool(row[2]), "uses_quoted_identifier": bool(row[3]),
                            "schema_bound": bool(row[4]), "uses_database_collation": bool(row[5]),
                            "recompiled": bool(row[6]), "null_on_null_input": bool(row[7]),
                            "execute_as_principal_id": int(row[8]) if row[8] is not None else None,
                        }
            except pyodbc.Error:
                warnings.append("Module definitions are partially unavailable to this database principal.")

        try:
            parameter_rows = cur.execute(
                """SELECT p.object_id, p.parameter_id, p.name, ty.name, p.max_length,
                          p.precision, p.scale, p.is_output, p.has_default_value,
                          CONVERT(nvarchar(4000), p.default_value), p.is_readonly
                   FROM sys.parameters p
                   JOIN sys.types ty ON ty.user_type_id = p.user_type_id
                   WHERE p.object_id IN (SELECT object_id FROM sys.objects WHERE is_ms_shipped = 0)
                   ORDER BY p.object_id, p.parameter_id"""
            ).fetchall()
            for row in parameter_rows:
                native_id = int(row[0])
                if native_id in object_meta:
                    object_meta[native_id]["parameters"].append({
                        "ordinal": int(row[1]), "name": str(row[2] or "RETURN_VALUE"),
                        "data_type": str(row[3]), "max_length": int(row[4]),
                        "precision": int(row[5]), "scale": int(row[6]),
                        "output": bool(row[7]), "has_default": bool(row[8]),
                        "default": str(row[9]) if row[9] is not None else None,
                        "readonly": bool(row[10]),
                    })
        except pyodbc.Error:
            warnings.append("Routine parameter metadata is partially unavailable.")

        try:
            for row in cur.execute(
                """SELECT object_id, type_desc FROM sys.trigger_events
                   WHERE object_id IN (SELECT object_id FROM sys.triggers WHERE parent_class = 1)
                   ORDER BY object_id, type_desc"""
            ).fetchall():
                native_id = int(row[0])
                if native_id in object_meta:
                    object_meta[native_id]["trigger_events"].append(str(row[1]))
        except pyodbc.Error:
            warnings.append("Trigger event metadata is partially unavailable.")

        record_phase("definitions")

        index_rows = cur.execute(
            """SELECT i.object_id, i.index_id, i.name, i.type_desc, i.is_unique,
                      i.is_primary_key, i.is_unique_constraint, i.is_disabled,
                      i.has_filter, i.filter_definition, ic.key_ordinal,
                      ic.is_included_column, c.column_id, c.name, ic.is_descending_key
               FROM sys.indexes i
               LEFT JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
               LEFT JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
               WHERE i.object_id IN (SELECT object_id FROM sys.objects WHERE is_ms_shipped = 0)
                 AND i.index_id > 0 AND i.is_hypothetical = 0
               ORDER BY i.object_id, i.index_id, ic.key_ordinal, ic.index_column_id"""
        ).fetchall()
        indexes: dict[tuple[int, int], dict[str, Any]] = {}
        column_index_names: dict[tuple[int, int], list[str]] = {}
        pk_columns: set[tuple[int, int]] = set()
        unique_column_sets: dict[int, list[set[int]]] = {}
        for row in index_rows:
            obj_native, index_native = int(row[0]), int(row[1])
            if obj_native not in object_meta:
                continue
            key = (obj_native, index_native)
            item = indexes.setdefault(key, {
                "id": _stable(context.scope_key, "index", f"{native_generation[obj_native]}:{index_native}"),
                "name": str(row[2] or f"index_{index_native}"), "type": str(row[3]),
                "unique": bool(row[4]), "primary_key": bool(row[5]),
                "unique_constraint": bool(row[6]), "disabled": bool(row[7]),
                "filter_definition": str(row[9]) if row[9] is not None else None,
                "columns": [], "included_columns": [], "column_ids": [], "usage": None,
            })
            if row[12] is not None:
                col_native, col_name = int(row[12]), str(row[13])
                column_index_names.setdefault((obj_native, col_native), []).append(item["name"])
                if bool(row[11]):
                    item["included_columns"].append(col_name)
                else:
                    item["columns"].append(col_name)
                    item["column_ids"].append(col_native)
                    if item["primary_key"]:
                        pk_columns.add((obj_native, col_native))
        for (obj_native, _), item in indexes.items():
            if item["unique"] and item["column_ids"]:
                unique_column_sets.setdefault(obj_native, []).append(set(item["column_ids"]))

        if context.capabilities["usage_statistics"]:
            try:
                usage_rows = cur.execute(
                    """SELECT object_id, index_id, user_seeks, user_scans, user_lookups,
                              user_updates, last_user_seek, last_user_scan, last_user_lookup
                       FROM sys.dm_db_index_usage_stats
                       WHERE database_id = DB_ID()"""
                ).fetchall()
                for row in usage_rows:
                    item = indexes.get((int(row[0]), int(row[1])))
                    if item:
                        item["usage"] = {
                            "seeks": int(row[2] or 0), "scans": int(row[3] or 0),
                            "lookups": int(row[4] or 0), "updates": int(row[5] or 0),
                            "last_seek": _iso(row[6]), "last_scan": _iso(row[7]),
                            "last_lookup": _iso(row[8]),
                        }
            except pyodbc.Error:
                context.capabilities["usage_statistics"] = False
                context.capabilities["missing_index_hints"] = False
                warnings.append("Index usage DMVs are not accessible to this database principal.")

        if context.capabilities["missing_index_hints"]:
            try:
                missing_rows = cur.execute(
                    """SELECT mid.object_id, mid.equality_columns, mid.inequality_columns,
                              mid.included_columns,
                              CONVERT(float, migs.avg_total_user_cost * migs.avg_user_impact
                                * (migs.user_seeks + migs.user_scans)) AS improvement_score,
                              migs.user_seeks, migs.user_scans, migs.last_user_seek
                       FROM sys.dm_db_missing_index_details mid
                       JOIN sys.dm_db_missing_index_groups mig
                         ON mig.index_handle = mid.index_handle
                       JOIN sys.dm_db_missing_index_group_stats migs
                         ON migs.group_handle = mig.index_group_handle
                       WHERE mid.database_id = DB_ID()"""
                ).fetchall()
                for row in missing_rows:
                    obj_native = int(row[0])
                    if obj_native not in object_meta:
                        continue
                    score = round(float(row[4] or 0), 2)
                    object_meta[obj_native]["warnings"].append({
                        "code": "MISSING_INDEX_OBSERVATION", "severity": "info",
                        "message": (
                            "SQL Server recorded a possible index opportunity for "
                            f"keys {row[1] or ''}{row[2] or ''} and includes {row[3] or 'none'} "
                            f"(observation score {score:g}, seeks {int(row[5] or 0)}, scans {int(row[6] or 0)})."
                        ),
                        "evidence": "observation", "last_observed": _iso(row[7]),
                    })
            except pyodbc.Error:
                context.capabilities["missing_index_hints"] = False
                warnings.append("Missing-index DMVs are not accessible to this database principal.")

        try:
            # dm_db_stats_properties executes once per statistic and made large catalogues
            # take tens of seconds to open. Keep the durable catalogue bounded; detailed
            # sampling properties belong to the optional, on-demand performance view.
            stats_rows = cur.execute(
                """SELECT s.object_id, s.stats_id, s.name, s.auto_created,
                          s.user_created, s.no_recompute, NULL,
                          NULL, NULL, NULL, NULL
                   FROM sys.stats s
                   WHERE s.object_id IN (SELECT object_id FROM sys.objects WHERE is_ms_shipped = 0)"""
            ).fetchall()
            for row in stats_rows:
                if int(row[0]) in object_meta:
                    object_meta[int(row[0])]["statistics"].append({
                        "id": _stable(context.scope_key, "statistics", f"{native_generation[int(row[0])]}:{row[1]}"),
                        "name": str(row[2]), "auto_created": bool(row[3]),
                        "user_created": bool(row[4]), "no_recompute": bool(row[5]),
                        "last_updated": _iso(row[6]), "rows": int(row[7]) if row[7] is not None else None,
                        "rows_sampled": int(row[8]) if row[8] is not None else None,
                        "modification_counter": int(row[9]) if row[9] is not None else None,
                        "persisted_sample_percent": float(row[10]) if row[10] is not None else None,
                    })
        except pyodbc.Error:
            warnings.append("Column statistics metadata is partially unavailable.")

        record_phase("indexes_and_statistics")

        constraint_rows = cur.execute(
            """SELECT kc.parent_object_id, kc.object_id, kc.name, kc.type_desc,
                      i.index_id
               FROM sys.key_constraints kc
               LEFT JOIN sys.indexes i ON i.object_id = kc.parent_object_id
                    AND i.index_id = kc.unique_index_id
               UNION ALL
               SELECT cc.parent_object_id, cc.object_id, cc.name, 'CHECK_CONSTRAINT', NULL
               FROM sys.check_constraints cc"""
        ).fetchall()
        check_defs = {
            int(r[0]): (str(r[1]), bool(r[2]), bool(r[3]))
            for r in cur.execute(
                "SELECT object_id, definition, is_not_trusted, is_disabled FROM sys.check_constraints"
            ).fetchall()
        }
        for row in constraint_rows:
            obj_native = int(row[0])
            if obj_native not in object_meta:
                continue
            constraint_native = int(row[1])
            kind = str(row[3])
            definition = check_defs.get(constraint_native)
            index = indexes.get((obj_native, int(row[4]))) if row[4] is not None else None
            object_meta[obj_native]["constraints"].append({
                "id": _stable(context.scope_key, "constraint", constraint_native),
                "name": str(row[2]), "kind": kind,
                "columns": list(index["columns"]) if index else [],
                "definition": definition[0] if definition else None,
                "trusted": not definition[1] if definition else None,
                "disabled": definition[2] if definition else None,
            })

        sensitivity: dict[tuple[int, int], str] = {}
        if context.capabilities["sensitivity_classification"]:
            try:
                for row in cur.execute(
                    """SELECT major_id, minor_id,
                              COALESCE(label, information_type, 'Classified')
                       FROM sys.sensitivity_classifications"""
                ).fetchall():
                    sensitivity[(int(row[0]), int(row[1]))] = str(row[2])
            except pyodbc.Error:
                context.capabilities["sensitivity_classification"] = False
                warnings.append("Sensitivity classification metadata is present but not visible.")

        column_rows = cur.execute(
            """SELECT c.object_id, c.column_id, c.name, c.column_id,
                      ty.name, c.max_length, c.precision, c.scale, c.is_nullable,
                      dc.definition, c.is_identity, c.is_computed, cc.definition,
                      CONVERT(nvarchar(max), ep.value), c.is_rowguidcol, c.is_sparse
               FROM sys.columns c
               JOIN sys.types ty ON ty.user_type_id = c.user_type_id
               LEFT JOIN sys.default_constraints dc ON dc.object_id = c.default_object_id
               LEFT JOIN sys.computed_columns cc ON cc.object_id = c.object_id AND cc.column_id = c.column_id
               LEFT JOIN sys.extended_properties ep ON ep.class = 1
                    AND ep.major_id = c.object_id AND ep.minor_id = c.column_id
                    AND ep.name = N'MS_Description'
               WHERE c.object_id IN (SELECT object_id FROM sys.objects WHERE is_ms_shipped = 0)
               ORDER BY c.object_id, c.column_id"""
        ).fetchall()
        sensitive_patterns = settings.schema_explorer_sensitive_patterns
        columns: list[dict[str, Any]] = []
        column_by_native: dict[tuple[int, int], dict[str, Any]] = {}
        for row in column_rows:
            obj_native, col_native = int(row[0]), int(row[1])
            object_id = native_to_id.get(obj_native)
            if not object_id:
                continue
            label = sensitivity.get((obj_native, col_native))
            lower_name = str(row[2]).lower()
            name_sensitive = any(
                pattern == lower_name or re.search(rf"(^|_){re.escape(pattern)}($|_)", lower_name)
                for pattern in sensitive_patterns
            )
            item = {
                "id": _stable(context.scope_key, "column", f"{native_generation[obj_native]}:{col_native}"),
                "snapshot_id": snapshot_id, "object_id": object_id,
                "native_id": col_native, "name": str(row[2]), "ordinal": int(row[3]),
                "data_type": str(row[4]), "max_length": int(row[5]) if row[5] is not None else None,
                "precision": int(row[6]) if row[6] is not None else None,
                "scale": int(row[7]) if row[7] is not None else None,
                "nullable": int(bool(row[8])), "default_value": str(row[9]) if row[9] is not None else None,
                "identity_flag": int(bool(row[10])), "computed_flag": int(bool(row[11])),
                "computed_definition": str(row[12]) if row[12] is not None else None,
                "primary_key_flag": int((obj_native, col_native) in pk_columns),
                "foreign_key_flag": 0, "unique_flag": int(any(
                    {col_native} == cols for cols in unique_column_sets.get(obj_native, [])
                )),
                "sensitive_flag": int(bool(label) or name_sensitive),
                "sensitivity_label": label or ("Name-pattern match" if name_sensitive else None),
                "description": str(row[13]) if row[13] is not None else None,
                "metadata_json": "", "content_hash": "",
            }
            metadata = {
                "rowguid": bool(row[14]), "sparse": bool(row[15]),
                "constraint_names": [],
                "index_names": sorted(set(column_index_names.get((obj_native, col_native), []))),
            }
            item["metadata_json"] = json.dumps(metadata, separators=(",", ":"))
            item["content_hash"] = _hash({**item, "snapshot_id": None})
            columns.append(item)
            column_by_native[(obj_native, col_native)] = item

        record_phase("columns")

        fk_rows = cur.execute(
            """SELECT fk.object_id, fk.name, fk.parent_object_id,
                      fk.referenced_object_id, fkc.constraint_column_id,
                      fkc.parent_column_id, pc.name, fkc.referenced_column_id, rc.name,
                      fk.delete_referential_action_desc, fk.update_referential_action_desc,
                      fk.is_disabled, fk.is_not_trusted
               FROM sys.foreign_keys fk
               JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
               JOIN sys.columns pc ON pc.object_id = fk.parent_object_id AND pc.column_id = fkc.parent_column_id
               JOIN sys.columns rc ON rc.object_id = fk.referenced_object_id AND rc.column_id = fkc.referenced_column_id
               ORDER BY fk.object_id, fkc.constraint_column_id"""
        ).fetchall()
        fk_groups: dict[int, dict[str, Any]] = {}
        for row in fk_rows:
            fk_native, src_native, tgt_native = int(row[0]), int(row[2]), int(row[3])
            if src_native not in native_to_id or tgt_native not in native_to_id:
                continue
            group = fk_groups.setdefault(fk_native, {
                "id": _stable(context.scope_key, "relationship", fk_native),
                "snapshot_id": snapshot_id, "native_id": fk_native, "name": str(row[1]),
                "source_id": native_to_id[src_native], "target_id": native_to_id[tgt_native],
                "source_native": src_native, "target_native": tgt_native,
                "source_name": "", "target_name": "", "mappings": [],
                "delete_action": str(row[9]), "update_action": str(row[10]),
                "disabled": bool(row[11]), "trusted": not bool(row[12]),
            })
            group["mappings"].append({
                "source_column": str(row[6]), "target_column": str(row[8]),
                "source_column_id": column_by_native[(src_native, int(row[5]))]["id"],
                "target_column_id": column_by_native[(tgt_native, int(row[7]))]["id"],
            })
            column_by_native[(src_native, int(row[5]))]["foreign_key_flag"] = 1

        object_by_native = {o["native_id"]: o for o in objects}
        object_by_id = {o["id"]: o for o in objects}
        columns_by_object: dict[str, list[dict[str, Any]]] = {}
        for column in columns:
            columns_by_object.setdefault(column["object_id"], []).append(column)
        column_by_id = {column["id"]: column for column in columns}
        relationships: list[dict[str, Any]] = []
        for fk_native, group in fk_groups.items():
            src = object_by_native[group["source_native"]]
            tgt = object_by_native[group["target_native"]]
            source_columns = {
                int(column_by_id[mapping["source_column_id"]]["native_id"])
                for mapping in group["mappings"]
            }
            one = any(source_columns == unique for unique in unique_column_sets.get(group["source_native"], []))
            cardinality = "one-to-one" if one else "many-to-one"
            for mapping in group["mappings"]:
                source_col = column_by_id[mapping["source_column_id"]]
                meta = json.loads(source_col["metadata_json"])
                meta["constraint_names"].append(group["name"])
                source_col["metadata_json"] = json.dumps(meta, separators=(",", ":"))
            item = {
                "id": group["id"], "snapshot_id": snapshot_id, "native_id": fk_native,
                "name": group["name"], "source_id": group["source_id"],
                "target_id": group["target_id"], "source_name": src["qualified_name"],
                "target_name": tgt["qualified_name"],
                "mappings_json": json.dumps(group["mappings"], separators=(",", ":")),
                "cardinality": cardinality, "delete_action": group["delete_action"],
                "update_action": group["update_action"], "derived_flag": 0,
                "evidence": "catalog", "content_hash": "",
            }
            item["content_hash"] = _hash({**item, "snapshot_id": None})
            relationships.append(item)
            object_meta[group["source_native"]]["constraints"].append({
                "id": group["id"], "name": group["name"], "kind": "FOREIGN_KEY",
                "columns": [m["source_column"] for m in group["mappings"]],
                "definition": None, "trusted": group["trusted"], "disabled": group["disabled"],
            })

        for obj_native, meta in object_meta.items():
            object_id = native_to_id.get(obj_native)
            if not object_id:
                continue
            by_name = {column["name"]: column for column in columns_by_object.get(object_id, [])}
            for constraint in meta["constraints"]:
                for name in constraint.get("columns", []):
                    column = by_name.get(name)
                    if column:
                        column_meta = json.loads(column["metadata_json"])
                        if constraint["name"] not in column_meta["constraint_names"]:
                            column_meta["constraint_names"].append(constraint["name"])
                        column["metadata_json"] = json.dumps(column_meta, separators=(",", ":"))
        for column in columns:
            column["content_hash"] = _hash({
                **{key: value for key, value in column.items() if key not in {"snapshot_id", "content_hash"}}
            })

        record_phase("relationships")

        dependencies: list[dict[str, Any]] = []
        try:
            dependency_rows = cur.execute(
                """SELECT d.referencing_id, d.referenced_id,
                          d.referencing_minor_id, d.referenced_minor_id,
                          COALESCE(OBJECT_SCHEMA_NAME(d.referencing_id) + '.', '') +
                            COALESCE(OBJECT_NAME(d.referencing_id), CONVERT(nvarchar(20), d.referencing_id)),
                          COALESCE(d.referenced_database_name + '.', '') +
                            COALESCE(d.referenced_schema_name + '.', '') +
                            COALESCE(d.referenced_entity_name, '<unresolved>'),
                          d.referenced_class_desc, d.is_ambiguous
                   FROM sys.sql_expression_dependencies d
                   WHERE d.referencing_id IS NOT NULL"""
            ).fetchall()
            seen_dependencies: set[str] = set()
            for row in dependency_rows:
                source_native = int(row[0])
                source_id = native_to_id.get(source_native)
                if not source_id:
                    continue
                target_id = native_to_id.get(int(row[1])) if row[1] is not None else None
                source_minor = int(row[2] or 0)
                target_minor = int(row[3] or 0)
                source_column = column_by_native.get((source_native, source_minor))
                target_column = (
                    column_by_native.get((int(row[1]), target_minor))
                    if row[1] is not None and target_minor
                    else None
                )
                signature = (
                    f"{source_native}:{source_minor}:{row[1]}:{target_minor}:"
                    f"{row[5]}:{row[6]}"
                )
                dep_id = _stable(context.scope_key, "dependency", signature)
                if dep_id in seen_dependencies:
                    continue
                seen_dependencies.add(dep_id)
                item = {
                    "id": dep_id, "snapshot_id": snapshot_id, "source_id": source_id,
                    "target_id": target_id, "source_name": str(row[4]),
                    "target_name": str(row[5]), "kind": str(row[6] or "OBJECT"),
                    "ambiguous_flag": int(bool(row[7])),
                    "source_column_id": source_column["id"] if source_column else None,
                    "target_column_id": target_column["id"] if target_column else None,
                    "content_hash": "",
                }
                item["content_hash"] = _hash({**item, "snapshot_id": None})
                dependencies.append(item)
        except pyodbc.Error:
            warnings.append("Dependency metadata could not be read; dynamic and inaccessible references remain partial.")

        record_phase("dependencies")

        for obj_native, meta in object_meta.items():
            meta["indexes"] = [
                {key: value for key, value in item.items() if key != "column_ids"}
                for (native, _), item in indexes.items() if native == obj_native
            ]
            meta["triggers"] = [
                {"id": native_to_id[trigger_native], "name": object_by_native[trigger_native]["name"],
                 "disabled": object_meta[trigger_native]["disabled"]}
                for trigger_native, trigger_meta in object_meta.items()
                if trigger_meta.get("parent_native_id") == obj_native and trigger_native in native_to_id
            ]
            obj = object_by_native[obj_native]
            if obj["kind"] == "table" and not any(c["kind"] == "PRIMARY_KEY_CONSTRAINT" for c in meta["constraints"]):
                meta["warnings"].append({
                    "code": "MISSING_PRIMARY_KEY", "severity": "warning",
                    "message": "Table has no primary key.", "evidence": "catalog",
                })
            key_signatures: dict[str, list[str]] = {}
            for idx in meta["indexes"]:
                signature = json.dumps([idx["columns"], idx["included_columns"], idx["filter_definition"]], sort_keys=True)
                key_signatures.setdefault(signature, []).append(idx["name"])
                usage = idx.get("usage")
                if usage and usage["seeks"] + usage["scans"] + usage["lookups"] == 0 and usage["updates"] > 0:
                    meta["warnings"].append({
                        "code": "INDEX_NOT_OBSERVED", "severity": "info",
                        "message": f"No reads were observed for index {idx['name']} in the current DMV window; {usage['updates']} updates were observed.",
                        "evidence": "observation",
                    })
            for names in key_signatures.values():
                if len(names) > 1:
                    meta["warnings"].append({
                        "code": "DUPLICATE_INDEX", "severity": "warning",
                        "message": f"Indexes {', '.join(names)} have the same key/include/filter signature.",
                        "evidence": "catalog",
                    })
            observed = [idx.get("usage") for idx in meta["indexes"] if idx.get("usage")]
            if obj["kind"] == "table" and obj.get("row_count") and observed and all(
                int(usage.get("seeks", 0)) + int(usage.get("scans", 0)) + int(usage.get("lookups", 0)) == 0
                for usage in observed
            ):
                meta["warnings"].append({
                    "code": "TABLE_ACTIVITY_NOT_OBSERVED", "severity": "info",
                    "message": "No reads were observed for this table's tracked indexes in the current SQL Server DMV window.",
                    "evidence": "observation",
                })
            obj["metadata_json"] = json.dumps(meta, separators=(",", ":"), default=str)
            obj["content_hash"] = _hash({
                **{k: v for k, v in obj.items() if k not in {"snapshot_id", "content_hash"}},
                "metadata": meta,
                "columns": [c["content_hash"] for c in columns_by_object.get(obj["id"], [])],
            })

        search_items: list[dict[str, Any]] = []
        for obj in objects:
            meta = json.loads(obj["metadata_json"])
            flags = [w["code"] for w in meta.get("warnings", [])]
            search_items.append(self._search_item(
                snapshot_id, obj["id"], obj["kind"], obj["name"], obj["qualified_name"],
                context.database_name, obj["schema_name"], None, None, None,
                obj["description"], flags,
            ))
            for constraint in meta.get("constraints", []):
                search_items.append(self._search_item(
                    snapshot_id, constraint["id"], "constraint", constraint["name"],
                    f"{obj['qualified_name']}.{constraint['name']}", context.database_name,
                    obj["schema_name"], obj["id"], obj["qualified_name"], None,
                    constraint.get("definition"), [constraint["kind"]],
                ))
            for index in meta.get("indexes", []):
                search_items.append(self._search_item(
                    snapshot_id, index["id"], "index", index["name"],
                    f"{obj['qualified_name']}.{index['name']}", context.database_name,
                    obj["schema_name"], obj["id"], obj["qualified_name"], None,
                    index.get("filter_definition"), [index["type"]],
                ))
        for col in columns:
            obj = object_by_id[col["object_id"]]
            flags = [name for enabled, name in [
                (col["primary_key_flag"], "PK"), (col["foreign_key_flag"], "FK"),
                (col["unique_flag"], "UNIQUE"), (col["sensitive_flag"], "SENSITIVE"),
                (col["identity_flag"], "IDENTITY"), (col["computed_flag"], "COMPUTED"),
            ] if enabled]
            search_items.append(self._search_item(
                snapshot_id, col["id"], "column", col["name"],
                f"{obj['qualified_name']}.{col['name']}", context.database_name,
                obj["schema_name"], obj["id"], obj["qualified_name"], col["data_type"],
                col["description"], flags,
            ))
        for rel in relationships:
            search_items.append(self._search_item(
                snapshot_id, rel["id"], "relationship", rel["name"], rel["name"],
                context.database_name, "", rel["source_id"], rel["source_name"], None,
                f"{rel['source_name']} -> {rel['target_name']}", [rel["cardinality"]],
            ))

        record_phase("normalization_and_search")

        after = self._catalog_stamp(cur)
        if before != after:
            raise CatalogChangedError("Database metadata changed while the catalogue snapshot was being collected.")
        return {
            "id": snapshot_id, "scope_key": context.scope_key,
            "permission_fingerprint": context.permission_fingerprint,
            "provider": self.name, "server_name": context.server_name,
            "database_name": context.database_name, "database_id": context.database_id,
            "catalog_stamp": after, "capabilities": context.capabilities,
            "warnings": warnings, "created_at": datetime.now(timezone.utc).isoformat(),
            "objects": objects, "columns": columns, "relationships": relationships,
            "dependencies": dependencies, "search_items": search_items,
        }

    @staticmethod
    def _search_item(snapshot_id: str, item_id: str, kind: str, name: str,
                     qualified_name: str, database: str, schema: str,
                     parent_id: Optional[str], parent_name: Optional[str],
                     data_type: Optional[str], description: Optional[str],
                     flags: Iterable[str]) -> dict[str, Any]:
        flag_list = list(flags)
        text = " ".join(filter(None, [name, qualified_name, data_type, description, *flag_list])).lower()
        return {
            "item_id": item_id, "snapshot_id": snapshot_id, "kind": kind,
            "name": name, "qualified_name": qualified_name, "database_name": database,
            "schema_name": schema, "parent_id": parent_id, "parent_name": parent_name,
            "data_type": data_type, "description": description, "search_text": text,
            "flags_json": json.dumps(flag_list, separators=(",", ":")),
        }

    def profile_column(self, conn: pyodbc.Connection, object_row: dict[str, Any],
                       column_row: dict[str, Any], include_samples: bool) -> dict[str, Any]:
        settings = get_settings()
        if not settings.schema_explorer_profiling_enabled:
            raise PermissionError("Column profiling is disabled by deployment policy.")
        if column_row.get("sensitive_flag"):
            raise PermissionError("Profiling is blocked for a sensitive or classified column.")
        schema = str(object_row["schema_name"])
        table = str(object_row["name"])
        column = str(column_row["name"])
        row_count = object_row.get("row_count")
        exact = row_count is not None and int(row_count) <= settings.schema_explorer_profile_sample_rows
        source_table = f"{_q(schema)}.{_q(table)}"
        source = source_table
        if not exact:
            sample_limit = settings.schema_explorer_profile_sample_rows
            source = (
                f"(SELECT TOP ({sample_limit}) {_q(column)} FROM {source_table} "
                f"TABLESAMPLE ({sample_limit} ROWS)) AS sampled_source"
            )
        qcol = _q(column)
        data_type = str(column_row.get("data_type") or "").lower()
        numeric_types = {"tinyint", "smallint", "int", "bigint", "decimal", "numeric", "money", "smallmoney", "float", "real"}
        directly_comparable = numeric_types | {
            "date", "datetime", "datetime2", "smalldatetime", "time", "char", "varchar",
            "nchar", "nvarchar", "binary", "varbinary",
        }
        aggregate_expr = qcol if data_type in directly_comparable else f"CONVERT(nvarchar(4000), {qcol})"
        numeric_expr = f"TRY_CONVERT(float, {qcol})" if data_type in numeric_types else "CONVERT(float, NULL)"
        sql = f"""SELECT COUNT_BIG(*) AS sampled_rows,
                         SUM(CASE WHEN {qcol} IS NULL THEN CONVERT(bigint,1) ELSE CONVERT(bigint,0) END) AS null_count,
                         COUNT_BIG(DISTINCT {aggregate_expr}) AS distinct_count,
                         MIN({aggregate_expr}) AS minimum_value, MAX({aggregate_expr}) AS maximum_value,
                         AVG(CONVERT(float, DATALENGTH({qcol}))) AS average_length,
                         SUM(CASE WHEN {qcol} IS NOT NULL AND CONVERT(nvarchar(4000), {qcol}) = N''
                                  THEN CONVERT(bigint,1) ELSE CONVERT(bigint,0) END) AS empty_string_count,
                         AVG({numeric_expr}) AS average_numeric
                  FROM {source}"""
        cur = conn.cursor()
        try:
            cur.timeout = settings.schema_explorer_profile_timeout_seconds
        except (AttributeError, pyodbc.Error):
            pass
        row = cur.execute(sql).fetchone()
        sampled = int(row[0] or 0)
        null_count = int(row[1] or 0)
        profile_warnings = [] if exact else [
            "Results are estimated from SQL Server TABLESAMPLE and may not be statistically uniform."
        ]
        if aggregate_expr != qcol:
            profile_warnings.append(
                "Distinct/minimum/maximum values use a 4,000-character comparable representation for this SQL Server data type."
            )
        result: dict[str, Any] = {
            "column_id": column_row["id"], "sampled_rows": sampled,
            "table_rows": object_row.get("row_count"), "exact": exact,
            "null_count": null_count,
            "null_percentage": round((null_count / sampled * 100), 3) if sampled else 0,
            "distinct_count": int(row[2] or 0), "minimum": self._json_value(row[3]),
            "maximum": self._json_value(row[4]),
            "average_length": round(float(row[5]), 2) if row[5] is not None else None,
            "duplicate_count": max(0, sampled - null_count - int(row[2] or 0)),
            "empty_string_count": int(row[6] or 0),
            "average_numeric": round(float(row[7]), 4) if row[7] is not None else None,
            "length_distribution": [],
            "sample_values": [], "warnings": profile_warnings,
        }
        length_rows = cur.execute(
            f"""SELECT TOP (20) DATALENGTH({qcol}) AS value_length, COUNT_BIG(*)
                FROM {source} WHERE {qcol} IS NOT NULL
                GROUP BY DATALENGTH({qcol}) ORDER BY DATALENGTH({qcol})"""
        ).fetchall()
        result["length_distribution"] = [
            {"length": int(r[0] or 0), "count": int(r[1])} for r in length_rows
        ]
        if include_samples:
            if not settings.schema_explorer_sample_values_enabled:
                raise PermissionError("Sample values are disabled by deployment policy.")
            sample_rows = cur.execute(
                f"""SELECT TOP (10) CONVERT(nvarchar(4000), {qcol}), COUNT_BIG(*)
                    FROM {source} WHERE {qcol} IS NOT NULL
                    GROUP BY CONVERT(nvarchar(4000), {qcol}) ORDER BY COUNT_BIG(*) DESC"""
            ).fetchall()
            result["sample_values"] = [
                {"value": str(r[0])[:256], "count": int(r[1])} for r in sample_rows
            ]
        return result

    def validate_relationship(self, conn: pyodbc.Connection, source_object: dict[str, Any],
                              target_object: dict[str, Any], relationship: dict[str, Any]) -> dict[str, Any]:
        settings = get_settings()
        if not settings.schema_explorer_profiling_enabled:
            raise PermissionError("Relationship validation is disabled by deployment policy.")
        mappings = relationship.get("column_mappings", [])
        if not mappings:
            raise ValueError("Relationship has no column mappings to validate.")
        source_table = f"{_q(str(source_object['schema_name']))}.{_q(str(source_object['name']))}"
        source = source_table
        row_count = source_object.get("row_count")
        exact = row_count is not None and int(row_count) <= settings.schema_explorer_profile_sample_rows
        if not exact:
            sample_limit = settings.schema_explorer_profile_sample_rows
            source = (
                f"(SELECT TOP ({sample_limit}) * FROM {source_table} "
                f"TABLESAMPLE ({sample_limit} ROWS))"
            )
        target = f"{_q(str(target_object['schema_name']))}.{_q(str(target_object['name']))}"
        joins = " AND ".join(
            f"src.{_q(str(mapping['source_column']))} = tgt.{_q(str(mapping['target_column']))}"
            for mapping in mappings
        )
        source_present = " AND ".join(
            f"src.{_q(str(mapping['source_column']))} IS NOT NULL" for mapping in mappings
        )
        target_missing = f"tgt.{_q(str(mappings[0]['target_column']))} IS NULL"
        cur = conn.cursor()
        try:
            cur.timeout = settings.schema_explorer_profile_timeout_seconds
        except (AttributeError, pyodbc.Error):
            pass
        row = cur.execute(
            f"""SELECT COUNT_BIG(*) AS tested_rows,
                       SUM(CASE WHEN {source_present} AND {target_missing}
                                THEN CONVERT(bigint,1) ELSE CONVERT(bigint,0) END) AS orphan_rows
                FROM {source} AS src LEFT JOIN {target} AS tgt ON {joins}"""
        ).fetchone()
        tested = int(row[0] or 0)
        orphan = int(row[1] or 0)
        return {
            "relationship_id": relationship["id"], "tested_rows": tested,
            "orphan_rows": orphan, "orphan_percentage": round(orphan / tested * 100, 4) if tested else 0,
            "exact": exact, "warnings": [] if exact else [
                "Validation used TABLESAMPLE and may not find every orphaned reference."
            ],
        }

    @staticmethod
    def _json_value(value: Any) -> Any:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value)
