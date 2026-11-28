"""Authentication and user-administration API views."""

from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from accounts.models import User
from accounts.permissions import IsAdminRole
from accounts.serializers import (
    LoginSerializer,
    RefreshSerializer,
    SetPasswordSerializer,
    UserAdminSerializer,
    UserCreateSerializer,
    UserSummarySerializer,
)


class LoginView(TokenObtainPairView):
    """POST /api/auth/login/ -> {access, refresh, user: {id, username, role}}."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    serializer_class = LoginSerializer


class RefreshView(TokenRefreshView):
    """POST /api/auth/refresh/ -> {access}."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    serializer_class = RefreshSerializer


class MeView(APIView):
    """GET /api/auth/me/ -> {id, username, role}."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return Response(UserSummarySerializer(request.user).data, status=status.HTTP_200_OK)


class UserAdminViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Admin-only user management endpoints under /api/users/."""

    queryset = User.objects.order_by("id")
    permission_classes = (IsAuthenticated, IsAdminRole)
    http_method_names = ["get", "post", "patch", "head", "options"]
    lookup_value_regex = r"\d+"

    def get_serializer_class(self):
        if self.action == "create":
            return UserCreateSerializer
        if self.action == "set_password":
            return SetPasswordSerializer
        return UserAdminSerializer

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        target_user = self.get_object()
        serializer = self.get_serializer(
            data=request.data,
            context={**self.get_serializer_context(), "target_user": target_user},
        )
        serializer.is_valid(raise_exception=True)
        target_user.set_password(serializer.validated_data["password"])
        target_user.save(update_fields=["password"])
        return Response(
            {"detail": "Password updated successfully.", "id": target_user.id},
            status=status.HTTP_200_OK,
        )
