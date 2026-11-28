import importlib
import os
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase

import config.settings as settings_module


class HealthAndSettingsTests(TestCase):
    def test_health_endpoint_returns_200_json_without_auth(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})

    def test_health_endpoint_ignores_invalid_bearer_token(self):
        response = self.client.get(
            "/health/",
            HTTP_AUTHORIZATION="Bearer invalid.token.value",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})


class SettingsConfigurationTests(SimpleTestCase):
    def test_timezone_and_debug_defaults(self):
        self.assertEqual(settings.TIME_ZONE, "Asia/Kolkata")
        self.assertTrue(settings.USE_TZ)
        self.assertFalse(settings.DEBUG)
        self.assertEqual(settings.AUTH_USER_MODEL, "accounts.User")

    def test_env_overrides_for_sqlite_database_url_hosts_cors_and_debug(self):
        try:
            with patch.dict(
                os.environ,
                {
                    "DJANGO_DEBUG": "1",
                    "DJANGO_SECRET_KEY": "test-secret-key-for-settings",
                    "DJANGO_ALLOWED_HOSTS": "api.example.com, localhost",
                    "CORS_ALLOWED_ORIGINS": "https://ui.example.com, http://localhost:5173",
                    "SQLITE_PATH": "/tmp/custom-wms.sqlite3",
                },
                clear=True,
            ):
                reloaded = importlib.reload(settings_module)
                self.assertTrue(reloaded.DEBUG)
                self.assertEqual(reloaded.SECRET_KEY, "test-secret-key-for-settings")
                self.assertEqual(reloaded.ALLOWED_HOSTS, ["api.example.com", "localhost"])
                self.assertEqual(
                    reloaded.CORS_ALLOWED_ORIGINS,
                    ["https://ui.example.com", "http://localhost:5173"],
                )
                self.assertEqual(
                    reloaded.DATABASES["default"]["ENGINE"],
                    "django.db.backends.sqlite3",
                )
                self.assertEqual(
                    reloaded.DATABASES["default"]["NAME"],
                    "/tmp/custom-wms.sqlite3",
                )

            with patch.dict(
                os.environ,
                {
                    "DJANGO_SECRET_KEY": "prod-secret-key",
                    "DATABASE_URL": "postgres://wms:pass@db.internal:5432/wms_db",
                },
                clear=True,
            ):
                reloaded = importlib.reload(settings_module)
                self.assertFalse(reloaded.DEBUG)
                self.assertEqual(
                    reloaded.DATABASES["default"]["ENGINE"],
                    "django.db.backends.postgresql",
                )
                self.assertEqual(reloaded.DATABASES["default"]["NAME"], "wms_db")

            with patch.dict(
                os.environ,
                {"DATABASE_URL": "postgres://wms:pass@db.internal:5432/wms_db"},
                clear=True,
            ):
                with self.assertRaises(ImproperlyConfigured):
                    importlib.reload(settings_module)
        finally:
            importlib.reload(settings_module)
