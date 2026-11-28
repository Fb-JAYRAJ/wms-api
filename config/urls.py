"""URL configuration for the Warehouse Management System API."""

from django.contrib import admin
from django.urls import include, path

from config.views import health_check

handler404 = "config.views.json_404"
handler500 = "config.views.json_500"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health_check, name="health"),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
]
