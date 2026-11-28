from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone


class Location(models.Model):
    """One cell of the 5x5 warehouse grid (A1..E5). A1 is the transient transfer point."""

    COLUMNS = ("A", "B", "C", "D", "E")
    ROWS = (1, 2, 3, 4, 5)
    TRANSFER_POINT_CODE = "A1"

    code = models.CharField(
        max_length=2,
        unique=True,
        validators=[
            RegexValidator(
                regex=r"^[A-E][1-5]$",
                message="Location code must be in A1..E5.",
            )
        ],
    )
    row = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    col = models.CharField(
        max_length=1,
        choices=[(col, col) for col in COLUMNS],
    )
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "col"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(row__gte=1, row__lte=5),
                name="warehouse_location_row_1_to_5",
            ),
            models.CheckConstraint(
                condition=models.Q(col__in=["A", "B", "C", "D", "E"]),
                name="warehouse_location_col_a_to_e",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(code="A1", is_transfer_point=True)
                    | (~models.Q(code="A1") & models.Q(is_transfer_point=False))
                ),
                name="warehouse_location_transfer_point_only_a1",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.col and self.row and self.code != f"{self.col}{self.row}":
            errors["code"] = f"Location code must match col+row ({self.col}{self.row})."
        expected_transfer = self.code == self.TRANSFER_POINT_CODE
        if self.is_transfer_point != expected_transfer:
            errors["is_transfer_point"] = "Only location A1 can and must be the transfer point."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        kind = "transfer" if self.is_transfer_point else "storage"
        return f"{self.code} ({kind})"


class Pallet(models.Model):
    """A pallet loaded into or unloaded from a storage location."""

    class Status(models.TextChoices):
        STORED = "stored", "Stored"
        UNLOADED = "unloaded", "Unloaded"

    pallet_number = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        related_name="pallets",
        limit_choices_to={"is_transfer_point": False},
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.STORED,
    )
    loaded_at = models.DateTimeField(default=timezone.now)
    unloaded_at = models.DateTimeField(null=True, blank=True)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="loaded_pallets",
    )
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="unloaded_pallets",
    )

    class Meta:
        ordering = ["-loaded_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["location"],
                condition=models.Q(status="stored"),
                name="unique_stored_pallet_per_location",
            ),
            models.UniqueConstraint(
                fields=["pallet_number"],
                condition=models.Q(status="stored"),
                name="unique_stored_pallet_number",
            ),
            models.UniqueConstraint(
                fields=["barcode"],
                condition=models.Q(status="stored"),
                name="unique_stored_barcode",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="warehouse_pallet_quantity_gt_zero",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["stored", "unloaded"]),
                name="warehouse_pallet_valid_status",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        for field_name in ("pallet_number", "barcode", "item_name"):
            value = getattr(self, field_name, "")
            if not value or not value.strip():
                errors[field_name] = "This field cannot be blank."

        if self.location_id and self.location.is_transfer_point:
            errors["location"] = "Transfer point A1 cannot store pallets."

        if self.status == self.Status.STORED and (
            self.unloaded_at is not None or self.unloaded_by_id is not None
        ):
            errors["status"] = "Stored pallets cannot have unloaded_at or unloaded_by set."

        if (
            self.unloaded_at is not None
            and self.loaded_at is not None
            and self.unloaded_at < self.loaded_at
        ):
            errors["unloaded_at"] = "unloaded_at cannot be earlier than loaded_at."

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.pallet_number} [{self.status}] @ {self.location.code}"


class Movement(models.Model):
    """Immutable audit log of pallet load/unload events with snapshotted pallet details."""

    class Type(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    pallet = models.ForeignKey(
        Pallet,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    type = models.CharField(max_length=16, choices=Type.choices)
    location_code = models.CharField(
        max_length=2,
        validators=[
            RegexValidator(
                regex=r"^[A-E][1-5]$",
                message="Location code must be in A1..E5.",
            )
        ],
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    pallet_number = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="warehouse_movement_quantity_gt_zero",
            ),
            models.CheckConstraint(
                condition=models.Q(type__in=["load", "unload"]),
                name="warehouse_movement_valid_type",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        for field_name in ("pallet_number", "barcode", "item_name"):
            value = getattr(self, field_name, "")
            if not value or not value.strip():
                errors[field_name] = "This field cannot be blank."
        if self.location_code == Location.TRANSFER_POINT_CODE:
            errors["location_code"] = "Movement location_code must reference a storage location, not A1."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.type} {self.pallet_number} @ {self.location_code}"


class Shuttle(models.Model):
    """Warehouse shuttle state persisted in the database."""

    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        BUSY = "busy", "Busy"
        CHARGING = "charging", "Charging"
        FAULT = "fault", "Fault"
        OFFLINE = "offline", "Offline"

    identifier = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.IDLE,
    )
    battery_percent = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["identifier"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(battery_percent__gte=0, battery_percent__lte=100),
                name="warehouse_shuttle_battery_0_to_100",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["idle", "busy", "charging", "fault", "offline"]),
                name="warehouse_shuttle_valid_status",
            ),
        ]

    def clean(self):
        super().clean()
        if not self.identifier or not self.identifier.strip():
            raise ValidationError({"identifier": "Identifier cannot be blank."})

    def __str__(self) -> str:
        return f"{self.identifier} ({self.status}, {self.battery_percent}%)"
