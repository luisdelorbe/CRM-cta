"""Tells the OpenAPI schema (/api/docs/) how the API is signed in to."""
from drf_spectacular.extensions import OpenApiAuthenticationExtension


class EntraTokenScheme(OpenApiAuthenticationExtension):
    target_class = "accounts.authentication.EntraTokenAuthentication"
    name = "EntraAccessToken"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "An Entra ID access token for api://<client id>/access_as_user.",
        }
