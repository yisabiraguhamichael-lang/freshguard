"""Core API routes mounted below /api/."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AnalyticsSummaryView,
    ChatClearAPIView,
    ChatMessageDestroyAPIView,
    ChatMessageListCreateAPIView,
    FoodItemViewSet,
    FoodStorageGuideAPIView,
    SensorLogViewSet,
)

app_name = "core"

router = DefaultRouter()
router.register("food", FoodItemViewSet, basename="food")
router.register("sensors", SensorLogViewSet, basename="sensor")

urlpatterns = [
    # Must precede the router: otherwise "storage-guide" is parsed as a food id.
    path(
        "food/storage-guide/",
        FoodStorageGuideAPIView.as_view(),
        name="food-storage-guide",
    ),
    path("", include(router.urls)),
    path("chat/", ChatMessageListCreateAPIView.as_view(), name="chat"),
    path("chat/clear/", ChatClearAPIView.as_view(), name="chat-clear"),
    path("chat/<int:pk>/", ChatMessageDestroyAPIView.as_view(), name="chat-detail"),
    path("analytics/summary/", AnalyticsSummaryView.as_view(), name="analytics-summary"),
]
