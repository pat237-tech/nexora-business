from django.urls import path

from . import views

urlpatterns = [path("entries", views.AuditEntriesView.as_view(), name="audit-entries")]
