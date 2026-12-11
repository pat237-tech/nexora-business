from django.urls import path

from . import views

urlpatterns = [
    path("tenants", views.PlatformTenantListView.as_view(), name="platform-tenants"),
    path("tenants/<str:pk>/suspend", views.PlatformSuspendView.as_view(), name="platform-suspend"),
    path("tenants/<str:pk>/reactivate", views.PlatformReactivateView.as_view(), name="platform-reactivate"),
]
