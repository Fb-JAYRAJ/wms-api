from types import SimpleNamespace

from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from accounts.permissions import IsAdminRole, IsAuditorOrAdmin, IsTechnicianOrAdmin
from accounts.serializers import UserAdminSerializer, UserCreateSerializer

User = get_user_model()


def assert_error_envelope(test_case, response, expected_status: int):
    test_case.assertEqual(response.status_code, expected_status)
    data = response.json()
    test_case.assertEqual(set(data.keys()), {"detail", "code", "field_errors"})
    test_case.assertIsInstance(data["detail"], str)
    test_case.assertTrue(len(data["detail"]) > 0)
    test_case.assertIsInstance(data["code"], str)
    test_case.assertTrue(len(data["code"]) > 0)
    test_case.assertIsInstance(data["field_errors"], dict)
    return data


class UserModelTests(TestCase):
    def test_default_role_is_technician_and_superuser_defaults_to_admin(self):
        tech = User.objects.create_user(username="tech1", password="strong-password-123")
        admin = User.objects.create_superuser(username="admin1", password="strong-password-123")

        self.assertEqual(tech.role, User.Role.TECHNICIAN)
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.is_staff)

    def test_invalid_role_rejected_by_validation_and_db_constraint(self):
        user = User(username="badrole", role="supervisor")
        user.set_password("strong-password-123")
        with self.assertRaises(ValidationError):
            user.full_clean()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create(username="badrole_db", role="supervisor", password="x")

    def test_inactive_user_cannot_authenticate_or_obtain_jwt(self):
        user = User.objects.create_user(
            username="removed_user",
            password="strong-password-123",
            role=User.Role.AUDITOR,
            is_active=False,
        )
        self.assertIsNone(authenticate(username="removed_user", password="strong-password-123"))

        serializer = TokenObtainPairSerializer(
            data={"username": user.username, "password": "strong-password-123"}
        )
        with self.assertRaises(AuthenticationFailed):
            serializer.is_valid(raise_exception=True)


class RolePermissionClassTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin = User.objects.create_user(
            username="perm_admin", password="StrongPassword123!", role=User.Role.ADMIN
        )
        self.auditor = User.objects.create_user(
            username="perm_auditor", password="StrongPassword123!", role=User.Role.AUDITOR
        )
        self.tech = User.objects.create_user(
            username="perm_tech", password="StrongPassword123!", role=User.Role.TECHNICIAN
        )
        self.inactive_admin = User.objects.create_user(
            username="perm_inactive_admin",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
            is_active=False,
        )

    def _req(self, user):
        request = self.factory.get("/api/test/")
        request.user = user
        return request

    def test_is_admin_role(self):
        perm = IsAdminRole()
        self.assertTrue(perm.has_permission(self._req(self.admin), None))
        self.assertFalse(perm.has_permission(self._req(self.auditor), None))
        self.assertFalse(perm.has_permission(self._req(self.tech), None))
        self.assertFalse(perm.has_permission(self._req(self.inactive_admin), None))
        self.assertFalse(
            perm.has_permission(self._req(SimpleNamespace(is_authenticated=False)), None)
        )

    def test_is_auditor_or_admin(self):
        perm = IsAuditorOrAdmin()
        self.assertTrue(perm.has_permission(self._req(self.admin), None))
        self.assertTrue(perm.has_permission(self._req(self.auditor), None))
        self.assertFalse(perm.has_permission(self._req(self.tech), None))
        self.assertFalse(perm.has_permission(self._req(self.inactive_admin), None))

    def test_is_technician_or_admin(self):
        perm = IsTechnicianOrAdmin()
        self.assertTrue(perm.has_permission(self._req(self.admin), None))
        self.assertTrue(perm.has_permission(self._req(self.tech), None))
        self.assertFalse(perm.has_permission(self._req(self.auditor), None))
        self.assertFalse(perm.has_permission(self._req(self.inactive_admin), None))


class AuthAndUserAdminAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin_password = "AdminSecurePass99!"
        self.auditor_password = "AuditorSecurePass99!"
        self.tech_password = "TechSecurePass99!"

        self.admin = User.objects.create_user(
            username="api_admin", password=self.admin_password, role=User.Role.ADMIN
        )
        self.auditor = User.objects.create_user(
            username="api_auditor", password=self.auditor_password, role=User.Role.AUDITOR
        )
        self.tech = User.objects.create_user(
            username="api_tech", password=self.tech_password, role=User.Role.TECHNICIAN
        )

    def _login(self, username: str, password: str) -> dict:
        response = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def _auth_client(self, username: str, password: str) -> APIClient:
        tokens = self._login(username, password)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        return client

    def test_login_refresh_and_me_contract(self):
        login_res = self.client.post(
            "/api/auth/login/",
            {"username": self.admin.username, "password": self.admin_password},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        payload = login_res.json()
        self.assertEqual(set(payload.keys()), {"access", "refresh", "user"})
        self.assertEqual(
            payload["user"],
            {"id": self.admin.id, "username": self.admin.username, "role": "admin"},
        )

        refresh_res = self.client.post(
            "/api/auth/refresh/",
            {"refresh": payload["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, 200)
        refreshed = refresh_res.json()
        self.assertEqual(set(refreshed.keys()), {"access"})

        me_client = APIClient()
        me_client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed['access']}")
        me_res = me_client.get("/api/auth/me/")
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(
            me_res.json(),
            {"id": self.admin.id, "username": self.admin.username, "role": "admin"},
        )

    def test_login_and_refresh_error_responses(self):
        bad_login = self.client.post(
            "/api/auth/login/",
            {"username": self.admin.username, "password": "wrong-password-123"},
            format="json",
        )
        assert_error_envelope(self, bad_login, 401)

        missing_fields = self.client.post("/api/auth/login/", {}, format="json")
        err = assert_error_envelope(self, missing_fields, 400)
        self.assertIn("username", err["field_errors"])
        self.assertIn("password", err["field_errors"])

        bad_refresh = self.client.post(
            "/api/auth/refresh/",
            {"refresh": "not-a-valid-jwt"},
            format="json",
        )
        err_refresh = assert_error_envelope(self, bad_refresh, 401)
        self.assertEqual(err_refresh["code"], "token_not_valid")

    def test_401_and_403_across_every_endpoint(self):
        anon = APIClient()
        auditor_client = self._auth_client(self.auditor.username, self.auditor_password)
        tech_client = self._auth_client(self.tech.username, self.tech_password)

        # /api/auth/me/ -> 401 unauthenticated, 200 for any active role
        assert_error_envelope(self, anon.get("/api/auth/me/"), 401)
        self.assertEqual(auditor_client.get("/api/auth/me/").status_code, 200)
        self.assertEqual(tech_client.get("/api/auth/me/").status_code, 200)

        # Admin-only endpoints: 401 unauthenticated, 403 for auditor & technician
        admin_endpoints = [
            ("get", "/api/users/", None),
            (
                "post",
                "/api/users/",
                {"username": "x", "password": "ValidPassword123!", "role": "auditor"},
            ),
            ("get", f"/api/users/{self.tech.id}/", None),
            ("patch", f"/api/users/{self.tech.id}/", {"role": "auditor"}),
            (
                "post",
                f"/api/users/{self.tech.id}/set-password/",
                {"password": "ValidPassword123!"},
            ),
        ]
        for method, path, body in admin_endpoints:
            kwargs = {"format": "json"} if body is not None else {}
            res_anon = getattr(anon, method)(path, body, **kwargs) if body else getattr(anon, method)(path)
            assert_error_envelope(self, res_anon, 401)

            res_auditor = (
                getattr(auditor_client, method)(path, body, **kwargs)
                if body
                else getattr(auditor_client, method)(path)
            )
            assert_error_envelope(self, res_auditor, 403)

            res_tech = (
                getattr(tech_client, method)(path, body, **kwargs)
                if body
                else getattr(tech_client, method)(path)
            )
            assert_error_envelope(self, res_tech, 403)

    def test_admin_lists_and_creates_auditor_or_technician_but_cannot_create_admin(self):
        admin_client = self._auth_client(self.admin.username, self.admin_password)

        list_res = admin_client.get("/api/users/")
        self.assertEqual(list_res.status_code, 200)
        users_list = list_res.json()
        self.assertEqual(len(users_list), 3)
        self.assertNotIn("password", users_list[0])

        create_auditor = admin_client.post(
            "/api/users/",
            {
                "username": "new_auditor",
                "password": "ValidAuditorPass#9",
                "role": "auditor",
            },
            format="json",
        )
        self.assertEqual(create_auditor.status_code, 201)
        created_data = create_auditor.json()
        self.assertEqual(created_data["username"], "new_auditor")
        self.assertEqual(created_data["role"], "auditor")
        self.assertTrue(created_data["is_active"])
        self.assertNotIn("password", created_data)

        create_tech = admin_client.post(
            "/api/users/",
            {
                "username": "new_tech",
                "password": "ValidTechPass#99",
                "role": "technician",
            },
            format="json",
        )
        self.assertEqual(create_tech.status_code, 201)
        self.assertEqual(create_tech.json()["role"], "technician")

        create_admin = admin_client.post(
            "/api/users/",
            {
                "username": "forbidden_admin",
                "password": "ValidAdminPass#9",
                "role": "admin",
            },
            format="json",
        )
        err = assert_error_envelope(self, create_admin, 400)
        self.assertIn("role", err["field_errors"])

    def test_patch_user_role_to_admin_returns_400_while_allowing_auditor_and_technician(self):
        second_admin = User.objects.create_user(
            username="second_admin_patch",
            password="SecondAdminPass99!",
            role=User.Role.ADMIN,
        )
        admin_client = self._auth_client(self.admin.username, self.admin_password)

        # Admin cannot promote technician or auditor to admin, nor assign admin via PATCH
        for target in (self.tech, self.auditor, second_admin):
            res = admin_client.patch(
                f"/api/users/{target.id}/",
                {"role": "admin"},
                format="json",
            )
            err = assert_error_envelope(self, res, 400)
            self.assertIn("role", err["field_errors"])

        self.tech.refresh_from_db()
        self.assertEqual(self.tech.role, User.Role.TECHNICIAN)

        # Switching between auditor and technician works
        to_auditor = admin_client.patch(
            f"/api/users/{self.tech.id}/",
            {"role": "auditor"},
            format="json",
        )
        self.assertEqual(to_auditor.status_code, 200)
        self.assertEqual(to_auditor.json()["role"], "auditor")

        # Demoting another admin when at least one active admin remains works
        demote_other = admin_client.patch(
            f"/api/users/{second_admin.id}/",
            {"role": "technician"},
            format="json",
        )
        self.assertEqual(demote_other.status_code, 200)
        self.assertEqual(demote_other.json()["role"], "technician")

    def test_password_rules_enforced_on_create_and_set_password(self):
        admin_client = self._auth_client(self.admin.username, self.admin_password)

        bad_passwords = [
            ("short11char", "too short"),
            (" ValidPassword99!", "leading space"),
            ("ValidPassword99! ", "trailing space"),
            ("Valid Password99!", "embedded space"),
            ("Valid\tPassword99!", "tab whitespace"),
            ("123456789012", "entirely numeric Django validator"),
            ("password1234", "common password Django validator"),
            (f"{self.tech.username}99!", "similar to username Django validator"),
        ]

        for bad_pw, label in bad_passwords:
            create_res = admin_client.post(
                "/api/users/",
                {
                    "username": self.tech.username if "similar" in label else "pw_test_user",
                    "password": bad_pw,
                    "role": "technician",
                },
                format="json",
            )
            if "similar" not in label:
                err_c = assert_error_envelope(self, create_res, 400)
                self.assertIn("password", err_c["field_errors"], msg=label)

            set_res = admin_client.post(
                f"/api/users/{self.tech.id}/set-password/",
                {"password": bad_pw},
                format="json",
            )
            err_s = assert_error_envelope(self, set_res, 400)
            self.assertIn("password", err_s["field_errors"], msg=label)

        # Valid password update works and allows login with new password
        ok_set = admin_client.post(
            f"/api/users/{self.tech.id}/set-password/",
            {"password": "BrandNewTechPass#2026"},
            format="json",
        )
        self.assertEqual(ok_set.status_code, 200)
        self._login(self.tech.username, "BrandNewTechPass#2026")

        not_found = admin_client.post(
            "/api/users/999999/set-password/",
            {"password": "BrandNewTechPass#2026"},
            format="json",
        )
        assert_error_envelope(self, not_found, 404)

    def test_admin_cannot_deactivate_or_change_own_role(self):
        second_admin = User.objects.create_user(
            username="second_admin", password="SecondAdminPass99!", role=User.Role.ADMIN
        )
        admin_client = self._auth_client(self.admin.username, self.admin_password)

        # Even with another active admin present, self-deactivation and self-role-change are blocked
        self_deactivate = admin_client.patch(
            f"/api/users/{self.admin.id}/",
            {"is_active": False},
            format="json",
        )
        err_deact = assert_error_envelope(self, self_deactivate, 400)
        self.assertEqual(err_deact["code"], "self_deactivation")
        self.assertIn("is_active", err_deact["field_errors"])

        self_demote = admin_client.patch(
            f"/api/users/{self.admin.id}/",
            {"role": "technician"},
            format="json",
        )
        err_role = assert_error_envelope(self, self_demote, 400)
        self.assertEqual(err_role["code"], "self_role_change")
        self.assertIn("role", err_role["field_errors"])

        # Admin CAN deactivate/demote another admin while at least one active admin remains
        deact_other = admin_client.patch(
            f"/api/users/{second_admin.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(deact_other.status_code, 200)
        second_admin.refresh_from_db()
        self.assertFalse(second_admin.is_active)

    def test_last_active_admin_can_never_be_deactivated_or_demoted(self):
        admin_client = self._auth_client(self.admin.username, self.admin_password)

        # Via API when only one active admin exists: self-protection blocks deactivating/demoting self
        res_deact = admin_client.patch(
            f"/api/users/{self.admin.id}/",
            {"is_active": False},
            format="json",
        )
        assert_error_envelope(self, res_deact, 400)

        # Also verify the last-active-admin guard directly independent of self-check
        request = APIRequestFactory().patch(f"/api/users/{self.admin.id}/")
        request.user = self.tech  # non-self caller to exercise last-admin guard directly
        deact_serializer = UserAdminSerializer(
            instance=self.admin,
            data={"is_active": False},
            partial=True,
            context={"request": request},
        )
        self.assertTrue(deact_serializer.is_valid())
        with self.assertRaises(Exception) as ctx_deact:
            deact_serializer.save()
        self.assertIn("is_active", ctx_deact.exception.detail)

        demote_serializer = UserAdminSerializer(
            instance=self.admin,
            data={"role": User.Role.AUDITOR},
            partial=True,
            context={"request": request},
        )
        self.assertTrue(demote_serializer.is_valid())
        with self.assertRaises(Exception) as ctx_demote:
            demote_serializer.save()
        self.assertIn("role", ctx_demote.exception.detail)

        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, User.Role.ADMIN)

    def test_deactivated_user_access_and_refresh_tokens_stop_working_immediately(self):
        admin_client = self._auth_client(self.admin.username, self.admin_password)
        tech_tokens = self._login(self.tech.username, self.tech_password)

        tech_client = APIClient()
        tech_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tech_tokens['access']}")
        self.assertEqual(tech_client.get("/api/auth/me/").status_code, 200)

        # Deactivate technician via admin API
        patch_res = admin_client.patch(
            f"/api/users/{self.tech.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertFalse(patch_res.json()["is_active"])

        # Existing access token must be rejected on the very next request
        me_after_deactivation = tech_client.get("/api/auth/me/")
        err_me = assert_error_envelope(self, me_after_deactivation, 401)
        self.assertEqual(err_me["code"], "user_inactive")

        # Existing refresh token and login must also be rejected
        refresh_after_deactivation = self.client.post(
            "/api/auth/refresh/",
            {"refresh": tech_tokens["refresh"]},
            format="json",
        )
        assert_error_envelope(self, refresh_after_deactivation, 401)

        login_after_deactivation = self.client.post(
            "/api/auth/login/",
            {"username": self.tech.username, "password": self.tech_password},
            format="json",
        )
        assert_error_envelope(self, login_after_deactivation, 401)

    def test_non_numeric_user_id_returns_404_and_duplicate_create_race_returns_400(self):
        admin_client = self._auth_client(self.admin.username, self.admin_password)

        for method, path, body in (
            ("get", "/api/users/abc/", None),
            ("patch", "/api/users/abc/", {"role": "auditor"}),
            ("post", "/api/users/abc/set-password/", {"password": "ValidPassword123!"}),
        ):
            res = (
                getattr(admin_client, method)(path, body, format="json")
                if body is not None
                else getattr(admin_client, method)(path)
            )
            assert_error_envelope(self, res, 404)

        serializer = UserCreateSerializer()
        with self.assertRaises(Exception) as ctx:
            serializer.create(
                {
                    "username": self.tech.username,
                    "password": "ValidPassword123!",
                    "role": User.Role.TECHNICIAN,
                }
            )
        self.assertIn("username", ctx.exception.detail)
