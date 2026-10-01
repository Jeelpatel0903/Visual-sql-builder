from __future__ import annotations

import base64
import os
import unittest
from unittest import mock

from config import get_settings
from database import crypto

_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
_LEGACY_TOKEN = (
    "gAAAAABqcsCARNK817la-QeAEWZj1t6LTJDm4X8lyqYg50E2xGduZnD2DqvmtSXj"
    "tD7tvtj3myOAp1FVB7nkr-3yRYfC_X5Z5lLXWufajg0tH5C4CHEiiAM="
)


class DatabaseCryptoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = mock.patch.dict(
            os.environ,
            {"ENCRYPTION_KEY": _KEY},
            clear=False,
        )
        self.environment.start()
        get_settings.cache_clear()

    def tearDown(self) -> None:
        self.environment.stop()
        get_settings.cache_clear()

    def test_round_trip_preserves_unicode_and_uses_fernet_layout(self) -> None:
        token = crypto.encrypt_secret("client secret ✓")
        decoded = base64.urlsafe_b64decode(token)

        self.assertEqual(0x80, decoded[0])
        self.assertEqual("client secret ✓", crypto.decrypt_secret(token))
        self.assertNotIn("client secret", token)

    def test_existing_pyca_fernet_token_remains_readable(self) -> None:
        self.assertEqual("legacy-secret-✓", crypto.decrypt_password(_LEGACY_TOKEN))

    def test_empty_values_remain_empty_without_a_token(self) -> None:
        self.assertEqual("", crypto.encrypt_password(""))
        self.assertEqual("", crypto.decrypt_password(""))

    def test_tampering_and_malformed_tokens_have_one_safe_error(self) -> None:
        token = crypto.encrypt_password("sensitive")
        tampered_bytes = bytearray(base64.urlsafe_b64decode(token))
        tampered_bytes[-1] ^= 1
        tampered = base64.urlsafe_b64encode(tampered_bytes).decode()
        candidates = [tampered, "not-base64", base64.urlsafe_b64encode(b"\x81" + b"x" * 80).decode()]

        for candidate in candidates:
            with self.subTest(candidate=candidate[:12]):
                with self.assertRaisesRegex(
                    ValueError,
                    "Stored password cannot be decrypted",
                ):
                    crypto.decrypt_password(candidate)

    def test_wrong_key_cannot_authenticate_a_token(self) -> None:
        token = crypto.encrypt_password("sensitive")
        os.environ["ENCRYPTION_KEY"] = base64.urlsafe_b64encode(b"1" * 32).decode()
        get_settings.cache_clear()
        with self.assertRaisesRegex(ValueError, "current ENCRYPTION_KEY"):
            crypto.decrypt_password(token)

    def test_invalid_installation_keys_fail_closed(self) -> None:
        for value, message in [
            ("not-base64", "URL-safe base64"),
            (base64.urlsafe_b64encode(b"short").decode(), "exactly 32 bytes"),
        ]:
            with self.subTest(value=value):
                os.environ["ENCRYPTION_KEY"] = value
                get_settings.cache_clear()
                with self.assertRaisesRegex(RuntimeError, message):
                    crypto.encrypt_password("sensitive")


if __name__ == "__main__":
    unittest.main()
