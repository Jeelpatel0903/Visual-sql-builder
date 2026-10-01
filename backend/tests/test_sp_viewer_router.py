import os
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from fastapi import HTTPException

os.environ.setdefault("ENCRYPTION_KEY", "test-key-not-used-by-sp-viewer")
os.environ.setdefault("SP_VIEWER_V2", "true")

from models.schemas import SpViewerAnalyzeRequest
from routers import sp


class SpViewerRouterTests(unittest.TestCase):
    def setUp(self):
        self.request = SpViewerAnalyzeRequest(
            session_id="test-session",
            object_name="dbo.usp_Report",
        )

    def test_missing_session_maps_to_401(self):
        with patch.object(sp.sessions, "connection_scope", side_effect=KeyError("missing")):
            with self.assertRaises(HTTPException) as raised:
                sp.analyze_sp_viewer(self.request)
        self.assertEqual(401, raised.exception.status_code)

    def test_concurrent_definition_change_maps_to_409(self):
        with (
            patch.object(sp.sessions, "connection_scope", return_value=nullcontext(object())),
            patch.object(
                sp.sp_viewer_service,
                "analyze",
                side_effect=sp.sp_viewer_service.ObjectChangedError("changed"),
            ),
        ):
            with self.assertRaises(HTTPException) as raised:
                sp.analyze_sp_viewer(self.request)
        self.assertEqual(409, raised.exception.status_code)

    def test_parser_unavailable_maps_to_503_without_regex_fallback(self):
        with (
            patch.object(sp.sessions, "connection_scope", return_value=nullcontext(object())),
            patch.object(
                sp.sp_viewer_service,
                "analyze",
                side_effect=sp.sp_viewer_service.ParserUnavailableError("unavailable"),
            ) as analyzer,
        ):
            with self.assertRaises(HTTPException) as raised:
                sp.analyze_sp_viewer(self.request)
        self.assertEqual(503, raised.exception.status_code)
        analyzer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
