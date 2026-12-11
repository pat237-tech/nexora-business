from django.urls import path

from . import views

urlpatterns = [
    path("", views.TenantView.as_view(), name="tenant"),
    path("establishments", views.EstablishmentListView.as_view(), name="establishments"),
    path("establishments/<str:pk>", views.EstablishmentDetailView.as_view(), name="establishment-detail"),
    path("export", views.TenantExportView.as_view(), name="tenant-export"),
]
