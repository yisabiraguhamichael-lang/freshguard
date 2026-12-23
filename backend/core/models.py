"""Food inventory, sensor telemetry and multilingual chat persistence models."""

from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from devices.models import FridgeDevice


class FoodItem(models.Model):
    """A food item stored inside one smart fridge."""

    class StorageLocation(models.TextChoices):
        FRIDGE = "Fridge", "Fridge"
        FREEZER = "Freezer", "Freezer"
        PANTRY = "Pantry", "Pantry"

    device = models.ForeignKey(
        FridgeDevice,
        on_delete=models.CASCADE,
        related_name="food_items",
        null=True,
        blank=True,
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="food_items_added",
    )
    name = models.CharField(max_length=150, db_index=True)
    category = models.CharField(max_length=100, blank=True, default="Uncategorized")
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(10000)],
    )
    expiry_date = models.DateField(db_index=True)
    storage_location = models.CharField(
        max_length=16,
        choices=StorageLocation.choices,
        default=StorageLocation.FRIDGE,
        db_index=True,
    )
    # Photo kept from the AI Insights upload. A FileField is used instead of an
    # ImageField so no extra Pillow dependency is needed on this host.
    image = models.FileField(
        upload_to="food-images/",
        blank=True,
        null=True,
        help_text="Photo of this food captured when it was identified.",
    )
    added_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["expiry_date", "-added_at"]
        indexes = [
            models.Index(fields=["device", "expiry_date"], name="food_device_expiry_idx"),
            models.Index(fields=["device", "storage_location"], name="food_device_storage_idx"),
        ]

    @property
    def days_until_expiry(self) -> int:
        """Calendar days until expiry; negative values mean already expired."""
        return (self.expiry_date - timezone.localdate()).days

    @property
    def freshness_status(self) -> str:
        """
        Operational freshness bucket.

        expired: expiry is before today
        expiring_soon: expires today or within the next three days
        fresh: more than three days remain
        """
        days = self.days_until_expiry
        if days < 0:
            return "expired"
        if days <= 3:
            return "expiring_soon"
        return "fresh"

    def __str__(self) -> str:
        location = self.device.device_uid if self.device_id else "account inventory"
        return f"{self.name} x{self.quantity} ({location})"


class SensorLog(models.Model):
    """A temperature/humidity/air-quality reading from a fridge."""

    device = models.ForeignKey(
        FridgeDevice,
        on_delete=models.CASCADE,
        related_name="sensor_logs",
    )
    temperature = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(-50), MaxValueValidator(100)],
        help_text="Celsius.",
    )
    humidity = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Relative humidity percentage.",
    )
    air_quality = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(10000)],
        help_text="Optional air-quality index or raw sensor value.",
    )
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(
                fields=["device", "-timestamp"],
                name="sensor_device_time_idx",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.device.device_uid}: {self.temperature}C / "
            f"{self.humidity}% at {self.timestamp:%Y-%m-%d %H:%M:%S}"
        )


class ChatMessage(models.Model):
    """A persisted chatbot exchange in one of the supported languages."""

    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        FRENCH = "fr", "French"
        KINYARWANDA = "rw", "Kinyarwanda"
        SWAHILI = "sw", "Swahili"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_messages",
    )
    user_message = models.TextField()
    bot_response = models.TextField()
    language = models.CharField(
        max_length=2,
        choices=Language.choices,
        default=Language.ENGLISH,
        db_index=True,
    )
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["user", "-timestamp"], name="chat_user_time_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user.username}: {self.user_message[:40]}"
