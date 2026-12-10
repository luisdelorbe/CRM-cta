from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from accounts import views as sign_in
from core.views import health

admin.site.site_header = "Internal CRM admin"
admin.site.site_title = "Internal CRM admin"

urlpatterns = [
    # --- API (used by the frontend) ---
    path("api/v1/", include(("crm.api_urls", "api"))),
    path("api/health/", health, name="health"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs"),
    # --- Django admin, for IT and Admins. It uses Microsoft sign-in too: no password form. ---
    path("admin/login/", RedirectView.as_view(pattern_name="accounts:login", query_string=True)),
    path("admin/logout/", sign_in.logout_view),
    path("admin/", admin.site.urls),
    path("auth/", include("accounts.urls")),
]
