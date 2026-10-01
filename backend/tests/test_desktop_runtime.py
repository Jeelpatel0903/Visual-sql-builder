from types import SimpleNamespace
import unittest

from main import _has_valid_desktop_token, settings


class DesktopRuntimeSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_token = settings.desktop_token

    def tearDown(self) -> None:
        settings.desktop_token = self.original_token

    @staticmethod
    def request(path: str, token: str = ""):
        return SimpleNamespace(
            url=SimpleNamespace(path=path),
            headers={"X-VSB-Desktop-Token": token} if token else {},
        )

    def test_web_mode_retains_existing_api_contract(self):
        settings.desktop_token = ""
        self.assertTrue(_has_valid_desktop_token(self.request("/api/health")))

    def test_desktop_api_requires_exact_per_launch_token(self):
        settings.desktop_token = "secret-token"
        self.assertFalse(_has_valid_desktop_token(self.request("/api/health")))
        self.assertFalse(_has_valid_desktop_token(self.request("/api/health", "wrong")))
        self.assertTrue(_has_valid_desktop_token(self.request("/api/health", "secret-token")))

    def test_static_frontend_does_not_require_api_token(self):
        settings.desktop_token = "secret-token"
        self.assertTrue(_has_valid_desktop_token(self.request("/")))
        self.assertTrue(_has_valid_desktop_token(self.request("/_next/static/app.js")))
