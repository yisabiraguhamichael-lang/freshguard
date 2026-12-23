"""Root URL configuration for the Smart Food Storage System API."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def api_root(_request):
    """Small, unauthenticated discovery document for the API surface."""
    return JsonResponse(
        {
            "service": "Smart Food Storage System API",
            "version": "1.0.0",
            "endpoints": {
                "auth": "/api/auth/",
                "devices": "/api/devices/",
                "food": "/api/food/",
                "sensors": "/api/sensors/",
                "chat": "/api/chat/",
                "analytics": "/api/analytics/summary/",
                "admin": "/admin/",
            },
        }
    )


urlpatterns = [
    path("", api_root, name="api-root"),
    path("admin/", admin.site.urls),
    path("api/auth/", include("users.urls")),
    path("api/devices/", include("devices.urls")),
    path("api/", include("core.urls")),
]

# Demo/dev only: Django serves uploaded food photos from MEDIA_ROOT. Production
# deployments should serve /media/ from nginx/Caddy instead.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
