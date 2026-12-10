from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    verbose_name = "Users and teams"

    def ready(self):
        from audit.tracking import track

        from . import schema  # noqa: F401  (registers the OpenAPI auth scheme)
        from .models import Team, TeamMembership, User

        track(User, exclude=["password", "last_login"])
        track(Team)
        track(TeamMembership)
