import importlib
import json
import os
import tempfile
import warnings
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.test import APIRequestFactory
from whitenoise.middleware import WhiteNoiseMiddleware

import config.settings as settings_module
from config.exceptions import ConflictError, custom_exception_handler
from config.views import json_500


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

    def test_unknown_route_returns_contract_404_json(self):
        response = self.client.get("/api/does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(),
            {"detail": "Not found.", "code": "not_found", "field_errors": {}},
        )

    def test_json_500_returns_contract_error_envelope(self):
        request = APIRequestFactory().get("/api/error/")
        response = json_500(request)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            json.loads(response.content),
            {"detail": "Internal server error.", "code": "server_error", "field_errors": {}},
        )


class ExceptionHandlerTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def _handle(self, exc):
        request = self.factory.get("/api/test/")
        return custom_exception_handler(exc, {"request": request, "view": None})

    def test_conflict_error_shape(self):
        response = self._handle(ConflictError("Location B2 is occupied.", code="location_occupied"))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.data,
            {
                "detail": "Location B2 is occupied.",
                "code": "location_occupied",
                "field_errors": {},
            },
        )

    def test_django_and_drf_validation_errors_normalize_to_contract_shape(self):
        drf_response = self._handle(
            ValidationError({"quantity": ["Ensure this value is greater than 0."]})
        )
        self.assertEqual(drf_response.status_code, 400)
        self.assertEqual(drf_response.data["field_errors"], {
            "quantity": ["Ensure this value is greater than 0."]
        })
        self.assertEqual(set(drf_response.data.keys()), {"detail", "code", "field_errors"})

        django_response = self._handle(DjangoValidationError({"code": ["Invalid location."]}))
        self.assertEqual(django_response.status_code, 400)
        self.assertEqual(django_response.data["field_errors"], {"code": ["Invalid location."]})
        self.assertEqual(set(django_response.data.keys()), {"detail", "code", "field_errors"})

        non_field = self._handle(ValidationError("Operation rejected.", code="invalid_state"))
        self.assertEqual(non_field.status_code, 400)
        self.assertEqual(
            non_field.data,
            {
                "detail": "Operation rejected.",
                "code": "invalid_state",
                "field_errors": {},
            },
        )

    def test_permission_and_not_found_normalize_to_contract_shape(self):
        forbidden = self._handle(PermissionDenied("Forbidden."))
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(
            forbidden.data,
            {"detail": "Forbidden.", "code": "permission_denied", "field_errors": {}},
        )

        not_found = self._handle(NotFound("Missing item."))
        self.assertEqual(not_found.status_code, 404)
        self.assertEqual(
            not_found.data,
            {"detail": "Missing item.", "code": "not_found", "field_errors": {}},
        )


class SettingsConfigurationTests(SimpleTestCase):
    def test_timezone_and_debug_defaults(self):
        self.assertEqual(settings.TIME_ZONE, "Asia/Kolkata")
        self.assertTrue(settings.USE_TZ)
        self.assertFalse(settings.DEBUG)
        self.assertEqual(settings.AUTH_USER_MODEL, "accounts.User")
        self.assertTrue(settings.WHITENOISE_AUTOREFRESH)
        self.assertEqual(
            settings.SECURE_PROXY_SSL_HEADER,
            ("HTTP_X_FORWARDED_PROTO", "https"),
        )

    def test_collectstatic_succeeds_into_temp_directory(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(STATIC_ROOT=tmpdir):
                call_command("collectstatic", interactive=False, verbosity=0)
            self.assertTrue(os.path.isdir(os.path.join(tmpdir, "admin")))

    def test_whitenoise_middleware_emits_no_warning_without_staticfiles_dir(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            WhiteNoiseMiddleware(lambda request: None)
        self.assertEqual(
            [str(w.message) for w in caught if "No directory at" in str(w.message)],
            [],
        )

    def test_env_overrides_for_sqlite_database_url_hosts_cors_and_debug(self):
        try:
            with patch.dict(
                os.environ,
                {
                    "DJANGO_DEBUG": "1",
                    "DJANGO_SECRET_KEY": "test-secret-key-for-settings",
                    "DJANGO_ALLOWED_HOSTS": "api.example.com, localhost",
                    "CORS_ALLOWED_ORIGINS": "https://ui.example.com/, http://localhost:5173",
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
                self.assertEqual(
                    reloaded.DATABASES["default"]["OPTIONS"],
                    {"timeout": 20, "transaction_mode": "IMMEDIATE"},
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
                pg_db = reloaded.DATABASES["default"]
                self.assertEqual(pg_db["ENGINE"], "django.db.backends.postgresql")
                self.assertEqual(pg_db["NAME"], "wms_db")
                self.assertEqual(pg_db["CONN_MAX_AGE"], 600)
                self.assertTrue(pg_db["CONN_HEALTH_CHECKS"])
                pg_options = pg_db.get("OPTIONS", {})
                self.assertNotIn("timeout", pg_options)
                self.assertNotIn("transaction_mode", pg_options)

            with patch.dict(
                os.environ,
                {"DATABASE_URL": "postgres://wms:pass@db.internal:5432/wms_db"},
                clear=True,
            ):
                with self.assertRaises(ImproperlyConfigured):
                    importlib.reload(settings_module)
        finally:
            importlib.reload(settings_module)

    def test_postgres_database_url_excludes_sqlite_options(self):
        try:
            with patch.dict(
                os.environ,
                {
                    "DJANGO_SECRET_KEY": "prod-secret-key",
                    "DATABASE_URL": "postgres://user:secret@pg.example.com:5432/warehouse?sslmode=require",
                },
                clear=True,
            ):
                reloaded = importlib.reload(settings_module)
                db_cfg = reloaded.DATABASES["default"]
                self.assertEqual(db_cfg["ENGINE"], "django.db.backends.postgresql")
                self.assertEqual(db_cfg["HOST"], "pg.example.com")
                self.assertEqual(db_cfg["PORT"], 5432)
                self.assertEqual(db_cfg["NAME"], "warehouse")
                self.assertEqual(db_cfg["USER"], "user")
                options = db_cfg.get("OPTIONS", {})
                self.assertEqual(options.get("sslmode"), "require")
                self.assertNotIn("timeout", options)
                self.assertNotIn("transaction_mode", options)
        finally:
            importlib.reload(settings_module)

    def test_database_selection_precedence_sqlite_path_over_database_url_over_default(self):
        try:
            # 1. SQLITE_PATH wins even if DATABASE_URL is also set (and requires no secret key)
            with patch.dict(
                os.environ,
                {
                    "SQLITE_PATH": "/tmp/precedence-eval.sqlite3",
                    "DATABASE_URL": "postgres://user:secret@pg.example.com:5432/warehouse",
                },
                clear=True,
            ):
                reloaded = importlib.reload(settings_module)
                db_cfg = reloaded.DATABASES["default"]
                self.assertEqual(db_cfg["ENGINE"], "django.db.backends.sqlite3")
                self.assertEqual(db_cfg["NAME"], "/tmp/precedence-eval.sqlite3")
                self.assertEqual(
                    db_cfg["OPTIONS"],
                    {"timeout": 20, "transaction_mode": "IMMEDIATE"},
                )

            # 2. DATABASE_URL used when SQLITE_PATH is unset/blank
            with patch.dict(
                os.environ,
                {
                    "SQLITE_PATH": "   ",
                    "DJANGO_SECRET_KEY": "prod-secret-key",
                    "DATABASE_URL": "postgres://user:secret@pg.example.com:5432/warehouse",
                },
                clear=True,
            ):
                reloaded = importlib.reload(settings_module)
                db_cfg = reloaded.DATABASES["default"]
                self.assertEqual(db_cfg["ENGINE"], "django.db.backends.postgresql")
                self.assertNotIn("timeout", db_cfg.get("OPTIONS", {}))
                self.assertNotIn("transaction_mode", db_cfg.get("OPTIONS", {}))

            # 3. Default db.sqlite3 used when neither SQLITE_PATH nor DATABASE_URL is set
            with patch.dict(os.environ, {}, clear=True):
                reloaded = importlib.reload(settings_module)
                db_cfg = reloaded.DATABASES["default"]
                self.assertEqual(db_cfg["ENGINE"], "django.db.backends.sqlite3")
                self.assertEqual(db_cfg["NAME"], str(reloaded.BASE_DIR / "db.sqlite3"))
                self.assertEqual(
                    db_cfg["OPTIONS"],
                    {"timeout": 20, "transaction_mode": "IMMEDIATE"},
                )
        finally:
            importlib.reload(settings_module)
