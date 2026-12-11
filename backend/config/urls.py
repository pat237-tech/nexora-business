from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from nexora.core.views import HealthView

urlpatterns = [
    path("api/health", HealthView.as_view(), name="health"),
    path("api/auth/", include("nexora.accounts.urls")),
    path("api/tenant/", include("nexora.core.urls")),
    path("api/audit/", include("nexora.audit.urls")),
    path("api/platform/", include("nexora.platform_console.urls")),
    path("api/schema", SpectacularAPIView.as_view(), name="schema"),
]
