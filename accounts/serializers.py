"""Serializers for JWT authentication and admin user management."""

from django.contrib.auth.password_validation import validate_password as django_validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, ErrorDetail
from rest_framework.validators import UniqueValidator
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)

from accounts.models import User


def validate_api_password(password: str, user: User | None = None) -> str:
    """Enforce min 12 chars, max 128 chars, no whitespace, and Django password validators."""
    if any(ch.isspace() for ch in password):
        raise serializers.ValidationError(
            "Password must not contain whitespace.",
            code="password_whitespace",
        )
    if len(password) < 12:
        raise serializers.ValidationError(
            "Password must be at least 12 characters long.",
            code="password_too_short",
        )
    if len(password) > 128:
        raise serializers.ValidationError(
            "Password must be at most 128 characters long.",
            code="password_too_long",
        )
    try:
        django_validate_password(password, user=user)
    except DjangoValidationError as exc:
        details = [
            ErrorDetail(err.messages[0], code=(err.code or "invalid_password"))
            for err in exc.error_list
        ]
        raise serializers.ValidationError(details) from exc
    return password


class UserSummarySerializer(serializers.ModelSerializer):
    """Minimal user identity returned by /api/auth/login/ and /api/auth/me/."""

    class Meta:
        model = User
        fields = ("id", "username", "role")
        read_only_fields = fields


class LoginSerializer(TokenObtainPairSerializer):
    """Issue access/refresh tokens along with {id, username, role}."""

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = UserSummarySerializer(self.user).data
        return data


class RefreshSerializer(TokenRefreshSerializer):
    """Refresh access token while rejecting deactivated or missing users cleanly."""

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except User.DoesNotExist as exc:
            raise AuthenticationFailed(
                self.error_messages["no_active_account"],
                "no_active_account",
            ) from exc


ASSIGNABLE_ROLE_CHOICES = (
    (User.Role.AUDITOR, "Auditor"),
    (User.Role.TECHNICIAN, "Technician"),
)


class UserAdminSerializer(serializers.ModelSerializer):
    """Serializer for listing, inspecting, and updating users by admins."""

    role = serializers.ChoiceField(
        choices=ASSIGNABLE_ROLE_CHOICES,
        error_messages={
            "invalid_choice": "Role must be auditor or technician; admin role cannot be assigned via API."
        },
    )

    class Meta:
        model = User
        fields = ("id", "username", "role", "is_active", "date_joined")
        read_only_fields = ("id", "username", "date_joined")

    def validate(self, attrs):
        instance = self.instance
        if instance is None:
            return attrs

        request = self.context.get("request")
        request_user = getattr(request, "user", None)
        new_role = attrs.get("role", instance.role)
        new_is_active = attrs.get("is_active", instance.is_active)

        if request_user is not None and instance.pk == request_user.pk:
            errors = {}
            error_code = None
            if new_is_active is False and instance.is_active is True:
                errors["is_active"] = "You cannot deactivate your own account."
                error_code = "self_deactivation"
            if new_role != instance.role:
                errors["role"] = "You cannot change your own role."
                error_code = error_code or "self_role_change"
            if errors:
                raise serializers.ValidationError(errors, code=error_code)

        return attrs

    def update(self, instance, validated_data):
        new_role = validated_data.get("role", instance.role)
        new_is_active = validated_data.get("is_active", instance.is_active)

        with transaction.atomic():
            locked_instance = User.objects.select_for_update().get(pk=instance.pk)
            if locked_instance.role == User.Role.ADMIN and locked_instance.is_active:
                if new_role != User.Role.ADMIN or not new_is_active:
                    other_active_admins = (
                        User.objects.select_for_update()
                        .filter(role=User.Role.ADMIN, is_active=True)
                        .exclude(pk=locked_instance.pk)
                        .count()
                    )
                    if other_active_admins == 0:
                        errors = {}
                        if not new_is_active:
                            errors["is_active"] = "The last active admin cannot be deactivated."
                        if new_role != User.Role.ADMIN:
                            errors["role"] = "The last active admin cannot be demoted."
                        raise serializers.ValidationError(errors, code="last_active_admin")

            return super().update(locked_instance, validated_data)


class UserCreateSerializer(serializers.ModelSerializer):
    """Create a new auditor or technician account (admins cannot create other admins)."""

    username = serializers.CharField(
        max_length=150,
        validators=[
            *User._meta.get_field("username").validators,
            UniqueValidator(
                queryset=User.objects.all(),
                message="A user with that username already exists.",
            ),
        ],
    )
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    role = serializers.ChoiceField(
        choices=ASSIGNABLE_ROLE_CHOICES,
        error_messages={
            "invalid_choice": "Role must be auditor or technician; admins cannot create admin accounts."
        },
    )

    class Meta:
        model = User
        fields = ("id", "username", "password", "role", "is_active", "date_joined")
        read_only_fields = ("id", "is_active", "date_joined")

    def validate(self, attrs):
        candidate_user = User(username=attrs["username"], role=attrs["role"])
        try:
            validate_api_password(attrs["password"], user=candidate_user)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail}) from exc
        return attrs

    def create(self, validated_data):
        try:
            with transaction.atomic():
                return User.objects.create_user(
                    username=validated_data["username"],
                    password=validated_data["password"],
                    role=validated_data["role"],
                )
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"username": ["A user with that username already exists."]},
                code="unique",
            ) from exc


class SetPasswordSerializer(serializers.Serializer):
    """Validate and apply a password reset by an admin."""

    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_password(self, value: str) -> str:
        return validate_api_password(value, user=self.context.get("target_user"))
