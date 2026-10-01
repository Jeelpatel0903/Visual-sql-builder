from __future__ import annotations

import unittest
from unittest import mock

from models.visual_sql import (
    VisualSqlEditRequest,
    VisualSqlLayoutMigrateRequest,
    VisualSqlParseRequest,
)
from routers import visual_sql
from services import visual_sql_service


def parse_payload() -> dict:
    return {
        "analyzer_version": "query-document-v3-test",
        "success": True,
        "source_hash": "a" * 64,
        "document": {
            "source_hash": "a" * 64,
            "document_version": 3,
            "root_id": "root",
            "read_only": True,
            "lossless": True,
            "nodes": [{
                "id": "root",
                "parent_id": None,
                "kind": "query_root",
                "label": "Query",
                "scope_id": "root",
                "recursive": False,
                "correlation_resolved": True,
                "span": {
                    "start_line": 1,
                    "start_column": 1,
                    "end_line": 1,
                    "end_column": 9,
                    "start_offset": 0,
                    "length": 8,
                },
                "capability": {
                    "view": "supported",
                    "edit": "supported",
                    "operations": ["add_projection"],
                    "reason_code": "V2_MINIMAL_PATCH_SUPPORTED",
                    "message": "Parser-owned patch.",
                    "evidence_status": "statically_proven",
                },
            }],
            "v2_fallback": None,
        },
        "diagnostics": [],
    }


class VisualSqlV3Tests(unittest.TestCase):
    def test_routes_cover_versioned_protocol(self) -> None:
        self.assertEqual(
            {
                "/api/visual-sql/v3/parse",
                "/api/visual-sql/v3/edit",
                "/api/visual-sql/v3/capabilities",
                "/api/visual-sql/v3/validate",
                "/api/visual-sql/v3/layout/migrate",
            },
            {route.path for route in visual_sql.router.routes},
        )

    def test_parse_requires_owned_feature_and_typed_v3_contract(self) -> None:
        with (
            mock.patch.object(visual_sql_service, "_require"),
            mock.patch.object(
                visual_sql_service, "_parser_context", return_value=16
            ),
            mock.patch.object(
                visual_sql_service.query_document_service,
                "_parser_request",
                return_value=parse_payload(),
            ) as parser,
        ):
            response = visual_sql_service.parse(
                "session",
                VisualSqlParseRequest(sql="SELECT 1", consistency_mode="exact"),
            )
        self.assertTrue(response.document.read_only)
        self.assertEqual("supported", response.document.nodes[0].capability.edit)
        self.assertEqual("/query/v3/parse", parser.call_args.args[0])

    def test_layout_migration_never_guesses_cross_version_identity(self) -> None:
        with mock.patch.object(visual_sql_service, "_require"):
            response = visual_sql_service.migrate_layout(
                "session",
                VisualSqlLayoutMigrateRequest(
                    source_hash="b" * 64,
                    from_version=2,
                    positions={"v2-table": {"x": 10, "y": 20}},
                ),
            )
        self.assertEqual({}, response.migrated_positions)
        self.assertEqual(["v2-table"], response.unresolved_ids)
        self.assertIn("recoverable", response.limitations[1])

    def test_blocked_edit_returns_stable_error_and_no_source(self) -> None:
        payload = {
            "analyzer_version": "query-document-v3-test",
            "success": False,
            "source": "SELECT 1",
            "source_hash": "a" * 64,
            "document": parse_payload()["document"],
            "diagnostics": [{
                "code": "V3_NODE_SOURCE_LOCKED",
                "severity": "error",
                "blocking": True,
                "message": "The node is source locked.",
                "remediation": "Edit SQL.",
                "span": None,
            }],
            "changed_ranges": [],
            "intended_ast_delta_proven": False,
            "equivalence_status": "unresolved",
        }
        with (
            mock.patch.object(visual_sql_service, "_require"),
            mock.patch.object(
                visual_sql_service, "_parser_context", return_value=16
            ),
            mock.patch.object(
                visual_sql_service.query_document_service,
                "_parser_request",
                return_value=payload,
            ),
            self.assertRaises(visual_sql_service.VisualSqlError) as raised,
        ):
            visual_sql_service.edit(
                "session",
                VisualSqlEditRequest(
                    sql="SELECT 1",
                    consistency_mode="exact",
                    base_source_hash="a" * 64,
                    expected_document_version=3,
                    expected_analyzer_version="query-document-v3-test",
                    node_id="locked",
                    operation={
                        "type": "remove_projection",
                        "projection_id": "p1",
                    },
                ),
            )
        self.assertEqual("V3_NODE_SOURCE_LOCKED", raised.exception.code)
        self.assertEqual(422, raised.exception.status)
