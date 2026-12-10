"""Building blocks shared by every CRM module.

Record-level permissions
------------------------
Business records (deals, accounts, documents, orders...) inherit from ``OwnedModel``.
Each record has an *owner* and, optionally, a *team*:

* Admins see and change everything.
* Everyone else sees the records they own and the records of the teams they belong to.
* Changing or deleting a record takes its owner, the lead of its team, or an Admin.
* Users whose only role is read-only (Viewer) never change anything.

Always start API querysets from ``Model.objects.visible_to(request.user)``;
``core.views.OwnedRecordViewSet`` does this for you.
"""
from django.apps import apps
from django.conf import settings
from django.db import models
from django.db.models import Q


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def team_ids_of(user):
    """A subquery of the IDs of the teams the user belongs to."""
    membership = apps.get_model("accounts", "TeamMembership")
    return membership.objects.filter(user=user).values("team_id")


class OwnedQuerySet(models.QuerySet):
    def visibility_filter(self, user):
        """The Q object for "records this user may see"; None means everything."""
        if user.is_crm_admin:
            return None
        return Q(owner=user) | Q(team_id__in=team_ids_of(user))

    def visible_to(self, user):
        if user is None or not user.is_authenticated or not user.is_active:
            return self.none()
        condition = self.visibility_filter(user)
        return self if condition is None else self.filter(condition)


class OwnedModel(TimeStampedModel):
    # PROTECT: people leave by being deactivated, never deleted, so their records keep an owner.
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    team = models.ForeignKey("accounts.Team", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )

    objects = OwnedQuerySet.as_manager()

    class Meta:
        abstract = True

    def can_be_changed_by(self, user):
        if not user.is_authenticated or not user.can_write:
            return False
        if user.is_crm_admin or self.owner_id == user.pk:
            return True
        return self.team_id is not None and user.leads_team(self.team_id)
