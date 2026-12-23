"""Device management endpoints with strict owner isolation."""

from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from users.permissions import IsAdminRole, IsOwnerOrAdmin, is_admin_user

from .models import FridgeDevice
from .serializers import FridgeDeviceSerializer


class FridgeDeviceViewSet(viewsets.ModelViewSet):
    """
    CRUD for smart fridges.

    Customers only see and mutate their own devices. Administrators see and
    manage every registered device.
    """

    serializer_class = FridgeDeviceSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrAdmin]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["device_uid", "name", "owner__username", "owner__email"]
    ordering_fields = ["created_at", "name", "device_uid", "is_online"]
    ordering = ["-created_at"]

    def get_queryset(self):
        queryset = FridgeDevice.objects.select_related("owner")
        if is_admin_user(self.request.user):
            return queryset
        return queryset.filter(owner=self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    @action(detail=True, methods=["post"], url_path="rotate-key")
    def rotate_key(self, request, pk=None):
        """Issue a replacement hardware key and invalidate the previous one."""
        device = self.get_object()
        new_key = device.rotate_api_key()
        return Response(
            {
                "id": device.id,
                "device_uid": device.device_uid,
                "api_key": new_key,
                "detail": "API key rotated. Update the device firmware now.",
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=["get"], permission_classes=[IsAdminRole])
    def summary(self, request):
        """Administrator-only fleet counts for the management dashboard."""
        queryset = self.get_queryset()
        return Response(
            {
                "total_devices": queryset.count(),
                "online_devices": queryset.filter(is_online=True).count(),
                "offline_devices": queryset.filter(is_online=False).count(),
            }
        )
