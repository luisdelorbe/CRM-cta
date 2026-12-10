from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models

from core.models import TimeStampedModel


class User(AbstractUser):
    """CRM user. Created the first time someone signs in with Microsoft; never has a local password.

    `entra_oid` is the person's stable object ID in Microsoft Entra ID. It is the key
    we match on, because email addresses and names can change.

    Roles come from Entra (app roles) and are mirrored into Django groups on every sign-in
    or API call. Teams are managed in the CRM by Admins.
    """

    entra_oid = models.UUIDField(unique=True, null=True, blank=True, editable=False)

    def __str__(self):
        return self.get_full_name() or self.email or self.username

    # --- Roles ------------------------------------------------------------------
    @property
    def crm_roles(self) -> set[str]:
        """The CRM roles of this user. Set from the access token during an API call."""
        if not hasattr(self, "_crm_roles"):
            self._crm_roles = set(self.groups.filter(name__in=settings.CRM_ROLES).values_list("name", flat=True))
        return self._crm_roles

    @crm_roles.setter
    def crm_roles(self, roles):
        self._crm_roles = set(roles)

    @property
    def is_crm_admin(self) -> bool:
        return self.is_active and (self.is_superuser or "Admin" in self.crm_roles)

    def has_role(self, *roles) -> bool:
        """True if the user has any of the roles. Admins have every role."""
        return self.is_crm_admin or (self.is_active and bool(self.crm_roles & set(roles)))

    @property
    def can_write(self) -> bool:
        """False for users whose only roles are read-only (Viewer)."""
        return self.is_crm_admin or bool(self.crm_roles - set(settings.CRM_READ_ONLY_ROLES))

    # --- Teams ------------------------------------------------------------------
    def _memberships(self) -> dict[int, bool]:
        """{team_id: is_lead}, loaded once per request."""
        if not hasattr(self, "_team_memberships"):
            self._team_memberships = dict(self.team_memberships.values_list("team_id", "is_lead"))
        return self._team_memberships

    def is_member_of(self, team) -> bool:
        return getattr(team, "pk", team) in self._memberships()

    def leads_team(self, team) -> bool:
        return self._memberships().get(getattr(team, "pk", team), False)


class TeamQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Teams whose content (e.g. documents attached to the team) the user can see: their own.

        Anyone signed in can still list every team's name, e.g. to pick one.
        """
        if user is None or not user.is_authenticated or not user.is_active:
            return self.none()
        return self if user.is_crm_admin else self.filter(memberships__user=user)


class Team(TimeStampedModel):
    """A group of people who share records, e.g. "Sales La Paz" or "Warehouse"."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, through="TeamMembership", related_name="teams")

    objects = TeamQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class TeamMembership(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="team_memberships")
    # A team lead can change and reassign every record of the team.
    is_lead = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["team", "user"], name="unique_team_member")]
        ordering = ["team__name", "user__first_name"]

    def __str__(self):
        return f"{self.user} in {self.team}{' (lead)' if self.is_lead else ''}"
