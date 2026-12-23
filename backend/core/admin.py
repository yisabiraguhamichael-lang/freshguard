"""Django admin registration for inventory, telemetry and chat."""

from django.contrib import admin

from .models import ChatMessage, FoodItem, SensorLog


@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "device",
        "category",
        "quantity",
        "storage_location",
        "expiry_date",
        "added_by",
        "added_at",
    )
    list_filter = ("storage_location", "category", "expiry_date")
    search_fields = ("name", "category", "device__device_uid", "device__name")
    raw_id_fields = ("device", "added_by")
    ordering = ("expiry_date",)


@admin.register(SensorLog)
class SensorLogAdmin(admin.ModelAdmin):
    list_display = (
        "device",
        "temperature",
        "humidity",
        "air_quality",
        "timestamp",
    )
    list_filter = ("device", "timestamp")
    search_fields = ("device__device_uid", "device__name")
    raw_id_fields = ("device",)
    ordering = ("-timestamp",)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("user", "language", "short_message", "timestamp")
    list_filter = ("language", "timestamp")
    search_fields = ("user__username", "user_message", "bot_response")
    raw_id_fields = ("user",)
    ordering = ("-timestamp",)
    readonly_fields = ("timestamp",)

    @admin.display(description="Message")
    def short_message(self, obj):
        return obj.user_message[:80]
