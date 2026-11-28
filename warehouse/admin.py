from django.contrib import admin

from warehouse.models import Location, Movement, Pallet, Shuttle


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "col", "row", "is_transfer_point")
    list_filter = ("is_transfer_point", "col", "row")


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = ("pallet_number", "barcode", "item_name", "quantity", "location", "status", "loaded_at")
    list_filter = ("status", "location")
    search_fields = ("pallet_number", "barcode", "item_name")


@admin.register(Movement)
class MovementAdmin(admin.ModelAdmin):
    list_display = ("type", "pallet_number", "location_code", "quantity", "user", "created_at")
    list_filter = ("type", "location_code")
    search_fields = ("pallet_number", "barcode", "item_name")


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent", "updated_at")
