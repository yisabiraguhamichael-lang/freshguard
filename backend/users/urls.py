"""Authentication URL routes mounted at /api/auth/."""

from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    AdminUserListAPIView,
    AppTokenObtainPairView,
    DemoPasswordResetAPIView,
    MeAPIView,
    RegisterAPIView,
)

app_name = "users"

urlpatterns = [
    path("register/", RegisterAPIView.as_view(), name="register"),
    path("login/", AppTokenObtainPairView.as_view(), name="login"),
    path("password-reset/", DemoPasswordResetAPIView.as_view(), name="password-reset"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("me/", MeAPIView.as_view(), name="me"),
    path("users/", AdminUserListAPIView.as_view(), name="user-list"),
]
