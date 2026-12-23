"""Django admin registration for fridge devices."""

from django.contrib import admin

from .models import FridgeDevice


@admin.register(FridgeDevice)
class FridgeDeviceAdmin(admin.ModelAdmin):
    list_display = (
        "device_uid",
        "name",
        "owner",
        "is_online",
        "created_at",
    )
    list_filter = ("is_online", "created_at")
    search_fields = ("device_uid", "name", "owner__username", "owner__email")
    readonly_fields = ("api_key", "created_at")
    raw_id_fields = ("owner",)
    ordering = ("-created_at",)
