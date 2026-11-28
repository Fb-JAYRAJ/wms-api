from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

User = get_user_model()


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
