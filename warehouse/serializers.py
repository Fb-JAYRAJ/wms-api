"""Serializers for warehouse locations, pallets, operations, shuttle, and movements."""

from rest_framework import serializers

from accounts.models import User
from warehouse.models import Location, Movement, Pallet, Shuttle
from warehouse.services import LOCATION_CODE_RE


class ActorSerializer(serializers.ModelSerializer):
    """Minimal user identity embedded in pallet and movement audit records."""

    class Meta:
        model = User
        fields = ("id", "username")
        read_only_fields = fields


class PalletSerializer(serializers.ModelSerializer):
    """Serializer for stored and unloaded pallet records."""

    location = serializers.CharField(source="location.code", read_only=True)
    loaded_by = ActorSerializer(read_only=True)
    unloaded_by = ActorSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Pallet
        fields = (
            "id",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "location",
            "status",
            "loaded_at",
            "unloaded_at",
            "loaded_by",
            "unloaded_by",
        )
        read_only_fields = fields


class LocationWithPalletSerializer(serializers.ModelSerializer):
    """Serializer for the 5x5 warehouse grid including the currently stored pallet."""

    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ("code", "row", "col", "is_transfer_point", "pallet")
        read_only_fields = fields

    def get_pallet(self, obj: Location):
        stored = getattr(obj, "stored_pallets", None)
        if stored is None:
            pallet = (
                obj.pallets.filter(status=Pallet.Status.STORED)
                .select_related("location", "loaded_by", "unloaded_by")
                .first()
            )
        else:
            pallet = stored[0] if stored else None
        if pallet is None:
            return None
        return PalletSerializer(pallet).data


class MovementSerializer(serializers.ModelSerializer):
    """Serializer for load/unload audit movement events."""

    user = ActorSerializer(read_only=True)

    class Meta:
        model = Movement
        fields = (
            "id",
            "pallet",
            "type",
            "location_code",
            "user",
            "created_at",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
        )
        read_only_fields = fields


class ShuttleSerializer(serializers.ModelSerializer):
    """Serializer for the warehouse shuttle status."""

    class Meta:
        model = Shuttle
        fields = ("id", "identifier", "status", "battery_percent", "updated_at")
        read_only_fields = fields


class StrictIntegerField(serializers.IntegerField):
    """IntegerField that rejects boolean values."""

    def to_internal_value(self, data):
        if isinstance(data, bool):
            self.fail("invalid")
        return super().to_internal_value(data)


def _validate_storage_location_code(value: str) -> str:
    if not LOCATION_CODE_RE.match(value):
        raise serializers.ValidationError(
            "Location must match pattern ^[A-E][1-5]$.",
            code="invalid_location",
        )
    if value == Location.TRANSFER_POINT_CODE:
        raise serializers.ValidationError(
            "Transfer point A1 cannot be used for pallet storage or unloading.",
            code="invalid_location",
        )
    return value


class LoadOperationSerializer(serializers.Serializer):
    """Validate inputs for POST /api/operations/load/."""

    pallet_number = serializers.CharField(
        min_length=1, max_length=50, trim_whitespace=True, allow_blank=False
    )
    barcode = serializers.CharField(
        min_length=1, max_length=50, trim_whitespace=True, allow_blank=False
    )
    item_name = serializers.CharField(
        min_length=1, max_length=120, trim_whitespace=True, allow_blank=False
    )
    quantity = StrictIntegerField(min_value=1, max_value=100000)
    location = serializers.CharField(allow_blank=True, trim_whitespace=False)

    def validate_location(self, value: str) -> str:
        return _validate_storage_location_code(value)


class UnloadOperationSerializer(serializers.Serializer):
    """Validate inputs for POST /api/operations/unload/."""

    location = serializers.CharField(allow_blank=True, trim_whitespace=False)

    def validate_location(self, value: str) -> str:
        return _validate_storage_location_code(value)
