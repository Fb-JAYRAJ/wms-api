"""URL routes for authentication and admin user management."""

from django.urls import include, path
from rest_framework.routers import SimpleRouter

from accounts.views import LoginView, MeView, RefreshView, UserAdminViewSet

router = SimpleRouter()
router.register("users", UserAdminViewSet, basename="user")

urlpatterns = [
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", MeView.as_view(), name="auth-me"),
    path("", include(router.urls)),
]
