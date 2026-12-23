"""Authentication and user-management API views."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from rest_framework import filters, generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from .permissions import IsAdminRole
from .serializers import (
    AdminUserSerializer,
    AppTokenObtainPairSerializer,
    RegisterSerializer,
    UserSerializer,
)

User = get_user_model()


class RegisterAPIView(generics.CreateAPIView):
    """Register a new customer account."""

    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            UserSerializer(user, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class DemoPasswordResetAPIView(APIView):
    """Local-demo password reset.

    This endpoint exists so the login page has a working "Forgot password?" flow
    on a machine with no mail server. It is deliberately disabled when
    ``DEBUG=False``; a real deployment must use Django's tokenised email reset
    instead of accepting a new password from an unauthenticated caller.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        if not settings.DEBUG:
            return Response(
                {
                    "detail": (
                        "Self-service password reset is not enabled in this deployment. "
                        "Contact your FreshGuard administrator."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        identifier = str(request.data.get("identifier", "")).strip()
        new_password = str(request.data.get("new_password", ""))
        if not identifier or not new_password:
            raise ValidationError({"detail": "Enter your username or email and a new password."})

        user = User.objects.filter(
            Q(username__iexact=identifier) | Q(email__iexact=identifier)
        ).first()
        # Do not reveal whether the identifier exists.
        if user is not None:
            try:
                validate_password(new_password, user)
            except DjangoValidationError as exc:
                raise ValidationError({"new_password": list(exc.messages)}) from exc
            user.set_password(new_password)
            user.save(update_fields=["password"])

        return Response(
            {
                "detail": (
                    "If that account exists, its password has been updated. "
                    "You can now sign in with the new password."
                )
            }
        )


class AppTokenObtainPairView(TokenObtainPairView):
    """Issue an access/refresh pair plus the authenticated user's profile."""

    serializer_class = AppTokenObtainPairSerializer
    permission_classes = [AllowAny]


class MeAPIView(generics.RetrieveAPIView):
    """Return the currently authenticated user's profile."""

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class AdminUserListAPIView(generics.ListAPIView):
    """List, search and order all users. Restricted to system owners."""

    queryset = User.objects.all().order_by("-date_joined")
    serializer_class = AdminUserSerializer
    permission_classes = [IsAdminRole]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["username", "email", "first_name", "last_name"]
    ordering_fields = ["date_joined", "username", "email", "role", "last_login"]
    ordering = ["-date_joined"]
