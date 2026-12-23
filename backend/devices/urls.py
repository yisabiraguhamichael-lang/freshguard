"""Device routes mounted at /api/devices/."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import FridgeDeviceViewSet

app_name = "devices"

router = DefaultRouter()
router.register("", FridgeDeviceViewSet, basename="device")

urlpatterns = [
    path("", include(router.urls)),
]
