"""API views for locations, pallets, operations, shuttle, movements, and dashboard."""

from django.db.models import Count, Prefetch, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAuditorOrAdmin, IsTechnicianOrAdmin
from warehouse.models import Location, Movement, Pallet, Shuttle
from warehouse.serializers import (
    LoadOperationSerializer,
    LocationWithPalletSerializer,
    MovementSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadOperationSerializer,
)
from warehouse.services import (
    WAREHOUSE_CAPACITY,
    build_occupancy_history,
    load_pallet,
    unload_pallet,
)

DEFAULT_MOVEMENTS_LIMIT = 100
MAX_MOVEMENTS_LIMIT = 500


class LocationListView(APIView):
    """GET /api/locations/ -> all 25 grid cells with any currently stored pallet inline."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        locations = Location.objects.prefetch_related(
            Prefetch(
                "pallets",
                queryset=Pallet.objects.filter(status=Pallet.Status.STORED).select_related(
                    "location", "loaded_by", "unloaded_by"
                ),
                to_attr="stored_pallets",
            )
        ).order_by("row", "col")
        return Response(
            LocationWithPalletSerializer(locations, many=True).data,
            status=status.HTTP_200_OK,
        )


class PalletListView(APIView):
    """GET /api/pallets/?status=stored|unloaded -> list pallets."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        queryset = Pallet.objects.select_related(
            "location", "loaded_by", "unloaded_by"
        ).order_by("-loaded_at", "-id")

        status_filter = request.query_params.get("status")
        if status_filter is not None and status_filter != "":
            if status_filter not in (Pallet.Status.STORED, Pallet.Status.UNLOADED):
                raise ValidationError(
                    {"status": ["Status filter must be 'stored' or 'unloaded'."]},
                    code="invalid_status",
                )
            queryset = queryset.filter(status=status_filter)

        return Response(
            PalletSerializer(queryset, many=True).data,
            status=status.HTTP_200_OK,
        )


class PalletDetailView(APIView):
    """GET /api/pallets/<id>/ -> single pallet detail."""

    permission_classes = (IsAuthenticated,)

    def get(self, request, pk: int):
        pallet = get_object_or_404(
            Pallet.objects.select_related("location", "loaded_by", "unloaded_by"),
            pk=pk,
        )
        return Response(PalletSerializer(pallet).data, status=status.HTTP_200_OK)


class LoadOperationView(APIView):
    """POST /api/operations/load/ -> transfer pallet from A1 into a free storage bay."""

    permission_classes = (IsAuthenticated, IsTechnicianOrAdmin)

    def post(self, request):
        serializer = LoadOperationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        location, pallet = load_pallet(
            user=request.user,
            location_code=data["location"],
            pallet_number=data["pallet_number"],
            barcode=data["barcode"],
            item_name=data["item_name"],
            quantity=data["quantity"],
        )
        return Response(
            {
                "location": LocationWithPalletSerializer(location).data,
                "pallet": PalletSerializer(pallet).data,
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadOperationView(APIView):
    """POST /api/operations/unload/ -> unload stored pallet from storage bay back to A1."""

    permission_classes = (IsAuthenticated, IsTechnicianOrAdmin)

    def post(self, request):
        serializer = UnloadOperationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        location, pallet = unload_pallet(
            user=request.user,
            location_code=serializer.validated_data["location"],
        )
        return Response(
            {
                "location": LocationWithPalletSerializer(location).data,
                "pallet": PalletSerializer(pallet).data,
            },
            status=status.HTTP_200_OK,
        )


class ShuttleView(APIView):
    """GET /api/shuttle/ -> current shuttle status and battery."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise NotFound("No shuttle record found.", code="not_found")
        return Response(ShuttleSerializer(shuttle).data, status=status.HTTP_200_OK)


class MovementListView(APIView):
    """GET /api/movements/ -> newest-first movement audit log (auditor/admin)."""

    permission_classes = (IsAuthenticated, IsAuditorOrAdmin)

    def get(self, request):
        raw_limit = request.query_params.get("limit")
        if raw_limit is None or raw_limit == "":
            limit = DEFAULT_MOVEMENTS_LIMIT
        else:
            try:
                limit = int(raw_limit)
            except ValueError as exc:
                raise ValidationError(
                    {"limit": ["Limit must be an integer between 1 and 500."]},
                    code="invalid_limit",
                ) from exc
            if limit < 1 or limit > MAX_MOVEMENTS_LIMIT:
                raise ValidationError(
                    {"limit": ["Limit must be between 1 and 500."]},
                    code="invalid_limit",
                )

        movements = Movement.objects.select_related("user").order_by(
            "-created_at", "-id"
        )[:limit]
        return Response(
            MovementSerializer(movements, many=True).data,
            status=status.HTTP_200_OK,
        )


class DashboardView(APIView):
    """GET /api/dashboard/ -> live counts, 7-day history, recent movements, and summary."""

    permission_classes = (IsAuthenticated, IsAuditorOrAdmin)

    def get(self, request):
        stored_qs = Pallet.objects.filter(status=Pallet.Status.STORED)
        aggregates = stored_qs.aggregate(
            occupied=Count("id"),
            total_stored_units=Coalesce(Sum("quantity"), 0),
            distinct_items=Count("item_name", distinct=True),
        )
        occupied = aggregates["occupied"]
        oldest_pallet = (
            stored_qs.select_related("location", "loaded_by", "unloaded_by")
            .order_by("loaded_at", "id")
            .first()
        )
        recent_movements = Movement.objects.select_related("user").order_by(
            "-created_at", "-id"
        )[:10]

        history = build_occupancy_history(live_occupied=occupied)

        return Response(
            {
                "capacity": WAREHOUSE_CAPACITY,
                "occupied": occupied,
                "free": WAREHOUSE_CAPACITY - occupied,
                "history": history,
                "recent_movements": MovementSerializer(recent_movements, many=True).data,
                "pallets_summary": {
                    "total_stored_units": aggregates["total_stored_units"],
                    "distinct_items": aggregates["distinct_items"],
                    "oldest_stored_pallet": (
                        PalletSerializer(oldest_pallet).data if oldest_pallet else None
                    ),
                },
            },
            status=status.HTTP_200_OK,
        )
