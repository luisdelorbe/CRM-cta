"""Version 1 of the API. Each CRM module registers its endpoints here."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from accounts.api import MeView, TeamViewSet, UserViewSet
from audit.api import AuditLogViewSet
from files.api import DocumentViewSet

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register("users", UserViewSet, basename="user")
router.register("teams", TeamViewSet, basename="team")
router.register("documents", DocumentViewSet, basename="document")
router.register("audit-log", AuditLogViewSet, basename="auditlog")

urlpatterns = [
    path("me/", MeView.as_view(), name="me"),
    path("", include(router.urls)),
]
