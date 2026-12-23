"""Serializers for smart fridge device registration."""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import FridgeDevice

User = get_user_model()


class FridgeDeviceSerializer(serializers.ModelSerializer):
    """Device representation. The API key is returned for firmware provisioning."""

    owner = serializers.PrimaryKeyRelatedField(read_only=True)
    owner_username = serializers.CharField(source="owner.username", read_only=True)

    class Meta:
        model = FridgeDevice
        fields = [
            "id",
            "device_uid",
            "name",
            "owner",
            "owner_username",
            "api_key",
            "is_online",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "owner",
            "owner_username",
            "api_key",
            "is_online",
            "created_at",
        ]

    def validate_device_uid(self, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise serializers.ValidationError("Device UID is required.")
        queryset = FridgeDevice.objects.filter(device_uid__iexact=normalized)
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError("This device UID is already registered.")
        return normalized

    def validate_name(self, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise serializers.ValidationError("Device name is required.")
        return normalized
