"""Domain operations and historical occupancy calculations for the warehouse."""

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from config.exceptions import ConflictError
from warehouse.models import Location, Movement, Pallet, Shuttle

WAREHOUSE_CAPACITY = 24
KOLKATA_TZ = ZoneInfo("Asia/Kolkata")
LOCATION_CODE_RE = re.compile(r"^[A-E][1-5]$")


def _ensure_shuttle_available() -> None:
    shuttle = Shuttle.objects.select_for_update().order_by("id").first()
    if shuttle is not None and shuttle.status in (
        Shuttle.Status.FAULT,
        Shuttle.Status.OFFLINE,
    ):
        raise ConflictError(
            f"Shuttle {shuttle.identifier} is currently {shuttle.status}.",
            code="shuttle_unavailable",
        )


def _conflict_from_integrity_error(
    exc: IntegrityError, location: Location, pallet_number: str, barcode: str
) -> ConflictError:
    message = str(exc).lower()
    if (
        "unique_stored_pallet_per_location" in message
        or "location_id" in message
        or Pallet.objects.filter(location=location, status=Pallet.Status.STORED).exists()
    ):
        return ConflictError(
            f"Location {location.code} is already occupied.",
            code="location_occupied",
        )
    if (
        "unique_stored_pallet_number" in message
        or "pallet_number" in message
        or Pallet.objects.filter(
            pallet_number=pallet_number, status=Pallet.Status.STORED
        ).exists()
    ):
        return ConflictError(
            f"Pallet number {pallet_number} is already stored.",
            code="duplicate_pallet",
        )
    if (
        "unique_stored_barcode" in message
        or "barcode" in message
        or Pallet.objects.filter(barcode=barcode, status=Pallet.Status.STORED).exists()
    ):
        return ConflictError(
            f"Barcode {barcode} is already stored.",
            code="duplicate_barcode",
        )
    return ConflictError(
        "Operation conflicts with current warehouse state.",
        code="conflict",
    )


def load_pallet(
    *,
    user,
    location_code: str,
    pallet_number: str,
    barcode: str,
    item_name: str,
    quantity: int,
) -> tuple[Location, Pallet]:
    """Atomically validate shuttle/location/uniqueness and load a pallet into storage."""
    with transaction.atomic():
        _ensure_shuttle_available()

        location = Location.objects.select_for_update().filter(code=location_code).first()
        if location is None or location.is_transfer_point:
            raise ValidationError(
                {"location": ["Location must be a valid storage bay (A2..E5)."]},
                code="invalid_location",
            )

        if Pallet.objects.filter(location=location, status=Pallet.Status.STORED).exists():
            raise ConflictError(
                f"Location {location.code} is already occupied.",
                code="location_occupied",
            )
        if Pallet.objects.filter(
            pallet_number=pallet_number, status=Pallet.Status.STORED
        ).exists():
            raise ConflictError(
                f"Pallet number {pallet_number} is already stored.",
                code="duplicate_pallet",
            )
        if Pallet.objects.filter(barcode=barcode, status=Pallet.Status.STORED).exists():
            raise ConflictError(
                f"Barcode {barcode} is already stored.",
                code="duplicate_barcode",
            )

        now = timezone.now()
        try:
            with transaction.atomic():
                pallet = Pallet.objects.create(
                    pallet_number=pallet_number,
                    barcode=barcode,
                    item_name=item_name,
                    quantity=quantity,
                    location=location,
                    status=Pallet.Status.STORED,
                    loaded_at=now,
                    loaded_by=user,
                )
        except IntegrityError as exc:
            raise _conflict_from_integrity_error(
                exc, location, pallet_number, barcode
            ) from exc

        Movement.objects.create(
            pallet=pallet,
            type=Movement.Type.LOAD,
            location_code=location.code,
            user=user,
            created_at=now,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
        )

        location.stored_pallets = [pallet]
        return location, pallet


def unload_pallet(*, user, location_code: str) -> tuple[Location, Pallet]:
    """Atomically validate shuttle/location/occupancy and unload a pallet from storage."""
    with transaction.atomic():
        _ensure_shuttle_available()

        location = Location.objects.select_for_update().filter(code=location_code).first()
        if location is None or location.is_transfer_point:
            raise ValidationError(
                {"location": ["Location must be a valid storage bay (A2..E5)."]},
                code="invalid_location",
            )

        pallet = (
            Pallet.objects.select_for_update()
            .select_related("location", "loaded_by", "unloaded_by")
            .filter(location=location, status=Pallet.Status.STORED)
            .first()
        )
        if pallet is None:
            raise ConflictError(
                f"Location {location.code} is empty.",
                code="location_empty",
            )

        now = timezone.now()
        pallet.status = Pallet.Status.UNLOADED
        pallet.unloaded_at = now
        pallet.unloaded_by = user
        pallet.save(update_fields=["status", "unloaded_at", "unloaded_by"])

        Movement.objects.create(
            pallet=pallet,
            type=Movement.Type.UNLOAD,
            location_code=location.code,
            user=user,
            created_at=now,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
        )

        location.stored_pallets = []
        return location, pallet


def build_occupancy_history(
    *,
    now: datetime | None = None,
    live_occupied: int | None = None,
    days: int = 7,
    capacity: int = WAREHOUSE_CAPACITY,
) -> list[dict]:
    """Compute occupancy and free capacity for the last `days` calendar days in Asia/Kolkata.

    Past days reflect occupancy at 23:59:59.999999 IST of that day based on Pallet
    loaded_at / unloaded_at timestamps; today reflects the live stored pallet count.
    """
    local_now = timezone.localtime(now or timezone.now(), KOLKATA_TZ)
    today = local_now.date()
    dates = [today - timedelta(days=offset) for offset in range(days - 1, -1, -1)]

    if live_occupied is None:
        live_occupied = Pallet.objects.filter(status=Pallet.Status.STORED).count()

    past_dates = dates[:-1]
    pallet_intervals: list[tuple[datetime, datetime | None]] = []
    if past_dates:
        first_cutoff = datetime.combine(
            past_dates[0], time(23, 59, 59, 999999), tzinfo=KOLKATA_TZ
        )
        last_cutoff = datetime.combine(
            past_dates[-1], time(23, 59, 59, 999999), tzinfo=KOLKATA_TZ
        )
        pallet_intervals = list(
            Pallet.objects.filter(loaded_at__lte=last_cutoff)
            .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gt=first_cutoff))
            .values_list("loaded_at", "unloaded_at")
        )

    history: list[dict] = []
    for day in dates:
        if day == today:
            occupied = live_occupied
        else:
            cutoff = datetime.combine(day, time(23, 59, 59, 999999), tzinfo=KOLKATA_TZ)
            occupied = sum(
                1
                for loaded_at, unloaded_at in pallet_intervals
                if loaded_at <= cutoff and (unloaded_at is None or unloaded_at > cutoff)
            )
        history.append(
            {
                "date": day.isoformat(),
                "occupied": occupied,
                "free": capacity - occupied,
            }
        )
    return history
