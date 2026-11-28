"""URL routes for warehouse endpoints."""

from django.urls import path

from warehouse.views import (
    DashboardView,
    LoadOperationView,
    LocationListView,
    MovementListView,
    PalletDetailView,
    PalletListView,
    ShuttleView,
    UnloadOperationView,
)

urlpatterns = [
    path("locations/", LocationListView.as_view(), name="location-list"),
    path("pallets/", PalletListView.as_view(), name="pallet-list"),
    path("pallets/<int:pk>/", PalletDetailView.as_view(), name="pallet-detail"),
    path("operations/load/", LoadOperationView.as_view(), name="operation-load"),
    path("operations/unload/", UnloadOperationView.as_view(), name="operation-unload"),
    path("shuttle/", ShuttleView.as_view(), name="shuttle-detail"),
    path("movements/", MovementListView.as_view(), name="movement-list"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
]
