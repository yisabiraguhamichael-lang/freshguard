"""Serializers for inventory, sensor telemetry, chat and API input validation."""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from devices.models import FridgeDevice
from users.permissions import is_admin_user

from .models import ChatMessage, FoodItem, SensorLog

User = get_user_model()


class FoodItemSerializer(serializers.ModelSerializer):
    """Food inventory representation with computed freshness information."""

    device_name = serializers.CharField(source="device.name", read_only=True, allow_null=True)
    device_uid = serializers.CharField(source="device.device_uid", read_only=True, allow_null=True)
    added_by_username = serializers.CharField(
        source="added_by.username", read_only=True, default=None
    )
    freshness_status = serializers.CharField(read_only=True)
    days_until_expiry = serializers.IntegerField(read_only=True)
    image_url = serializers.SerializerMethodField()

    def get_image_url(self, obj: FoodItem) -> str | None:
        if not obj.image:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.image.url) if request else obj.image.url

    class Meta:
        model = FoodItem
        fields = [
            "id",
            "device",
            "device_name",
            "device_uid",
            "added_by",
            "added_by_username",
            "name",
            "category",
            "quantity",
            "expiry_date",
            "storage_location",
            "image",
            "image_url",
            "freshness_status",
            "days_until_expiry",
            "added_at",
        ]
        read_only_fields = [
            "id",
            "added_by",
            "added_by_username",
            "added_at",
            "freshness_status",
            "days_until_expiry",
        ]
        extra_kwargs = {
            "device": {"required": False, "allow_null": True},
        }

    def validate_device(self, device: FridgeDevice | None) -> FridgeDevice | None:
        if device is None:
            return None
        request = self.context.get("request")
        if request and not is_admin_user(request.user):
            if device.owner_id != request.user.id:
                raise serializers.ValidationError(
                    "You can only add food to one of your own devices."
                )
        return device

    def validate_name(self, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise serializers.ValidationError("Food name is required.")
        return normalized

    def validate_category(self, value: str) -> str:
        return value.strip() or "Uncategorized"


class SensorLogSerializer(serializers.ModelSerializer):
    """Telemetry serializer that accepts either JWT or device-key writes."""

    device_name = serializers.CharField(source="device.name", read_only=True)
    device_uid = serializers.CharField(source="device.device_uid", read_only=True)

    class Meta:
        model = SensorLog
        fields = [
            "id",
            "device",
            "device_name",
            "device_uid",
            "temperature",
            "humidity",
            "air_quality",
            "timestamp",
        ]
        read_only_fields = ["id", "device_name", "device_uid"]
        extra_kwargs = {
            "device": {"required": False, "allow_null": False},
            "timestamp": {"required": False},
        }

    def validate_temperature(self, value):
        if value < -50 or value > 100:
            raise serializers.ValidationError(
                "Temperature must be between -50 and 100 Celsius."
            )
        return value

    def validate_humidity(self, value):
        if value < 0 or value > 100:
            raise serializers.ValidationError(
                "Humidity must be between 0 and 100 percent."
            )
        return value

    def validate_air_quality(self, value):
        if value is not None and (value < 0 or value > 10000):
            raise serializers.ValidationError(
                "Air quality must be between 0 and 10000."
            )
        return value


class ChatRequestSerializer(serializers.Serializer):
    """Input contract for POST /api/chat/."""

    message = serializers.CharField(max_length=500, trim_whitespace=True)
    language = serializers.ChoiceField(
        choices=ChatMessage.Language.choices,
        default=ChatMessage.Language.ENGLISH,
    )


class ChatMessageSerializer(serializers.ModelSerializer):
    """Persisted chat exchange returned by the chat endpoints."""

    user = serializers.PrimaryKeyRelatedField(read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = ChatMessage
        fields = [
            "id",
            "user",
            "username",
            "user_message",
            "bot_response",
            "language",
            "timestamp",
        ]
        read_only_fields = fields
