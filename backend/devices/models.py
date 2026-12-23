"""Fridge device model with a cryptographically secure hardware API key."""

import secrets

from django.conf import settings
from django.db import models


def generate_device_api_key() -> str:
    """Generate a URL-safe 64-character key suitable for ESP32 storage."""
    return secrets.token_urlsafe(48)


class FridgeDevice(models.Model):
    """A physical or simulated smart fridge owned by a customer."""

    device_uid = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        help_text="Stable hardware identifier, for example FRIDGE-001.",
    )
    name = models.CharField(max_length=120)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="fridge_devices",
    )
    api_key = models.CharField(
        max_length=128,
        unique=True,
        editable=False,
        default=generate_device_api_key,
        help_text="Secret used by ESP32 firmware in the X-Device-API-Key header.",
    )
    is_online = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["owner", "created_at"], name="device_owner_created_idx"),
        ]

    def rotate_api_key(self, save: bool = True) -> str:
        """Replace the hardware key; the previous key stops working immediately."""
        self.api_key = generate_device_api_key()
        if save:
            self.save(update_fields=["api_key"])
        return self.api_key

    def mark_seen(self) -> None:
        """Mark the device online after a valid sensor transmission."""
        if not self.is_online:
            self.is_online = True
            self.save(update_fields=["is_online"])

    def __str__(self) -> str:
        return f"{self.name} ({self.device_uid})"
