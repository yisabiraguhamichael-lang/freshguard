"""DRF authentication for ESP32 devices using the X-Device-API-Key header."""

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import FridgeDevice


class DeviceAPIKeyAuthentication(BaseAuthentication):
    """
    Authenticate an IoT device via its API key.

    The authenticated user is the device owner so normal ownership checks apply,
    while ``request.auth`` contains the FridgeDevice itself. Views can therefore
    force writes to the authenticated device and ignore a spoofed payload ID.
    """

    header_name = "X-Device-API-Key"
    meta_key = "HTTP_X_DEVICE_API_KEY"

    def authenticate(self, request):
        api_key = request.META.get(self.meta_key)
        if not api_key:
            return None

        api_key = api_key.strip()
        if not api_key:
            raise AuthenticationFailed("Device API key must not be blank.")

        try:
            device = FridgeDevice.objects.select_related("owner").get(api_key=api_key)
        except FridgeDevice.DoesNotExist as exc:
            raise AuthenticationFailed("Invalid device API key.") from exc

        if not device.owner.is_active:
            raise AuthenticationFailed("The device owner account is inactive.")

        return device.owner, device

    def authenticate_header(self, request) -> str:
        return self.header_name
