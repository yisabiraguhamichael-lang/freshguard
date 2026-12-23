"""Inventory, telemetry, chatbot and analytics endpoints."""

from datetime import timedelta
import logging

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from rest_framework import filters, generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from devices.authentication import DeviceAPIKeyAuthentication
from devices.models import FridgeDevice
from users.permissions import is_admin_user
from utils.chatbot import answer_question
from utils.food_storage import suggestion_for

from .models import ChatMessage, FoodItem, SensorLog
from .serializers import (
    ChatMessageSerializer,
    ChatRequestSerializer,
    FoodItemSerializer,
    SensorLogSerializer,
)

logger = logging.getLogger(__name__)
User = get_user_model()


class FoodItemViewSet(viewsets.ModelViewSet):
    """
    Food inventory CRUD.

    Customers are restricted to devices they own. Administrators can inspect
    and manage inventory across the entire fleet. Query parameters support
    device, category, storage location, freshness status, search and ordering.
    """

    serializer_class = FoodItemSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "category", "device__name", "device__device_uid"]
    ordering_fields = ["added_at", "expiry_date", "name", "quantity", "category"]
    ordering = ["expiry_date"]

    def get_queryset(self):
        queryset = FoodItem.objects.select_related("device", "added_by", "device__owner")
        if not is_admin_user(self.request.user):
            queryset = queryset.filter(
                Q(device__owner=self.request.user)
                | Q(device__isnull=True, added_by=self.request.user)
            )

        params = self.request.query_params

        device_id = params.get("device")
        if device_id:
            try:
                queryset = queryset.filter(device_id=int(device_id))
            except (TypeError, ValueError):
                return queryset.none()

        category = params.get("category")
        if category:
            queryset = queryset.filter(category__iexact=category.strip())

        storage_location = params.get("storage_location")
        if storage_location:
            queryset = queryset.filter(storage_location__iexact=storage_location.strip())

        today = timezone.localdate()
        expiring_limit = today + timedelta(days=3)
        freshness = (params.get("status") or params.get("freshness") or "").lower()
        if freshness == "expired":
            queryset = queryset.filter(expiry_date__lt=today)
        elif freshness in {"expiring", "expiring_soon"}:
            queryset = queryset.filter(
                expiry_date__gte=today,
                expiry_date__lte=expiring_limit,
            )
        elif freshness == "fresh":
            queryset = queryset.filter(expiry_date__gt=expiring_limit)

        return queryset

    def perform_create(self, serializer):
        serializer.save(added_by=self.request.user)


class FoodStorageGuideAPIView(APIView):
    """Suggested storage location and expiry date for recognised food names.

    The AI Insights screen calls this after a successful identification so a
    user can save the photo, location and an estimated expiry date to inventory
    in one step. General estimates only — not food-safety guarantees.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        food = (request.query_params.get("food") or "").strip()
        if not food:
            return Response(
                {"detail": "Provide a food name with ?food=<name>."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        suggestion = suggestion_for(food, today=timezone.localdate())
        if suggestion is None:
            return Response(
                {
                    "detail": "No storage guide is available for that food.",
                    "food": food,
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(suggestion)


class SensorLogViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """
    Temperature, humidity and air-quality telemetry.

    Writes are accepted from either:

    * an authenticated customer using JWT (dashboard simulation), or
    * ESP32 firmware using the ``X-Device-API-Key`` header.

    Hardware writes are forced onto the device that owns the supplied key, which
    prevents one device from injecting readings into another fridge.
    """

    serializer_class = SensorLogSerializer
    authentication_classes = [JWTAuthentication, DeviceAPIKeyAuthentication]
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["timestamp", "temperature", "humidity", "air_quality"]
    ordering = ["-timestamp"]

    def get_queryset(self):
        queryset = SensorLog.objects.select_related("device", "device__owner")
        if not is_admin_user(self.request.user):
            queryset = queryset.filter(device__owner=self.request.user)

        device_id = self.request.query_params.get("device")
        if device_id:
            try:
                queryset = queryset.filter(device_id=int(device_id))
            except (TypeError, ValueError):
                return queryset.none()
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        authenticated_device = (
            request.auth if isinstance(request.auth, FridgeDevice) else None
        )
        payload_device = serializer.validated_data.get("device")

        if authenticated_device is not None:
            if payload_device is not None and payload_device.pk != authenticated_device.pk:
                raise ValidationError(
                    {"device": "The payload device does not match the API key."}
                )
            device = authenticated_device
        else:
            if payload_device is None:
                raise ValidationError(
                    {"device": "A device ID is required when using JWT authentication."}
                )
            device = payload_device
            if not is_admin_user(request.user) and device.owner_id != request.user.id:
                raise PermissionDenied("You can only submit readings for your own devices.")

        log = serializer.save(device=device)
        device.mark_seen()

        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    @action(detail=False, methods=["get"], url_path="latest")
    def latest(self, request):
        """Return the newest reading for a device, or null if none exist."""
        queryset = self.filter_queryset(self.get_queryset())
        reading = queryset.first()
        if reading is None:
            return Response(None)
        return Response(self.get_serializer(reading).data)


class ChatMessageListCreateAPIView(generics.ListCreateAPIView):
    """
    List the current user's chat history or ask the multilingual assistant.

    POST body: ``{"message": "...", "language": "en|fr|rw|sw"}``
    """

    serializer_class = ChatMessageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return ChatMessage.objects.filter(user=self.request.user).select_related("user")

    def create(self, request, *args, **kwargs):
        request_serializer = ChatRequestSerializer(data=request.data)
        request_serializer.is_valid(raise_exception=True)
        message = request_serializer.validated_data["message"]
        language = request_serializer.validated_data["language"]

        try:
            result = answer_question(message, language, user=request.user)
        except ValueError as exc:
            raise ValidationError({"message": str(exc)}) from exc
        except Exception:
            logger.exception("Unexpected chatbot failure.")
            return Response(
                {"detail": "The chat service is temporarily unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        chat = ChatMessage.objects.create(
            user=request.user,
            user_message=message,
            bot_response=result.answer,
            language=language,
        )
        response_serializer = self.get_serializer(chat)
        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
            headers=self.get_success_headers(response_serializer.data),
        )


class ChatMessageDestroyAPIView(generics.DestroyAPIView):
    """Delete a single chat message owned by the signed-in user."""

    serializer_class = ChatMessageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = ChatMessage.objects.select_related("user")
        if is_admin_user(self.request.user):
            return queryset
        return queryset.filter(user=self.request.user)


class ChatClearAPIView(APIView):
    """Delete every chat message owned by the signed-in user."""

    permission_classes = [IsAuthenticated]

    def delete(self, request):
        queryset = ChatMessage.objects.filter(user=request.user)
        if is_admin_user(request.user) and request.query_params.get("all") == "1":
            queryset = ChatMessage.objects.all()
        deleted, _ = queryset.delete()
        return Response({"deleted": deleted}, status=status.HTTP_200_OK)


class AnalyticsSummaryView(APIView):
    """
    Aggregated KPIs for the customer dashboard and administrator overview.

    A customer sees only their own devices; an administrator sees the whole
    fleet unless they narrow the result with ``?device=<id>``.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        admin = is_admin_user(request.user)
        devices = FridgeDevice.objects.all()
        if not admin:
            devices = devices.filter(owner=request.user)

        device_id = request.query_params.get("device")
        if device_id:
            try:
                device_id = int(device_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"device": "Device must be a numeric ID."}) from exc
            devices = devices.filter(pk=device_id)

        devices = devices.select_related("owner")
        device_count = devices.count()

        if device_id:
            foods = FoodItem.objects.filter(device__in=devices)
        elif admin:
            foods = FoodItem.objects.all()
        else:
            foods = FoodItem.objects.filter(
                Q(device__in=devices)
                | Q(device__isnull=True, added_by=request.user)
            )
        today = timezone.localdate()
        expiring_limit = today + timedelta(days=3)

        latest_sensor = (
            SensorLog.objects.filter(device__in=devices)
            .select_related("device")
            .order_by("-timestamp")
            .first()
        )

        payload = {
            "scope": "admin" if admin else "customer",
            "total_devices": device_count,
            "online_devices": devices.filter(is_online=True).count(),
            "total_food_items": foods.count(),
            "fresh_items": foods.filter(expiry_date__gt=expiring_limit).count(),
            "expiring_soon_items": foods.filter(
                expiry_date__gte=today,
                expiry_date__lte=expiring_limit,
            ).count(),
            "expired_items": foods.filter(expiry_date__lt=today).count(),
            "latest_sensor": (
                SensorLogSerializer(latest_sensor, context={"request": request}).data
                if latest_sensor
                else None
            ),
        }

        if admin:
            payload["users"] = {
                "total": User.objects.count(),
                "admins": User.objects.filter(role=User.Role.ADMIN).count(),
                "customers": User.objects.filter(role=User.Role.CUSTOMER).count(),
            }

        return Response(payload)
