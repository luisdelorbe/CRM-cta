from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import models

from core.context import client_ip, current_request, current_user


class AuditLog(models.Model):
    """Append-only record of who did what, to which record, and when.

    Record changes (create/update/delete) are written automatically for every model registered
    with ``audit.tracking.track``. Sign-ins and other events are written with ``AuditLog.record``.
    """

    class Action(models.TextChoices):
        CREATE = "create"
        UPDATE = "update"
        DELETE = "delete"
        DOWNLOAD = "download"
        SIGN_IN = "sign_in"
        SIGN_IN_REJECTED = "sign_in_rejected"
        SIGN_OUT = "sign_out"
        ROLES_CHANGED = "roles_changed"

    # Who did it. Empty for changes made by the system (e.g. roles copied from Entra, scripts).
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=50, choices=Action.choices)
    # The record it happened to, if any.
    content_type = models.ForeignKey(ContentType, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    object_id = models.CharField(max_length=64, blank=True)
    object_repr = models.CharField(max_length=200, blank=True)
    # {"field": [old value, new value]} for record changes.
    changes = models.JSONField(default=dict, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["content_type", "object_id"], name="audit_record_idx"),
            models.Index(fields=["actor", "created_at"], name="audit_actor_idx"),
        ]

    def __str__(self):
        target = f" {self.object_repr}" if self.object_repr else ""
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.actor or 'system'} {self.action}{target}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Audit log entries can't be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log entries can't be deleted.")

    @property
    def record_type(self):
        return self.content_type and f"{self.content_type.app_label}.{self.content_type.model}"

    _CURRENT = object()

    @classmethod
    def record(cls, action, *, target=None, actor=_CURRENT, changes=None, request=None, **detail):
        """Write one entry. The actor and IP default to the current request's."""
        request = request or current_request()
        if actor is cls._CURRENT:
            actor = current_user()
        return cls.objects.create(
            actor=actor,
            action=action,
            content_type=ContentType.objects.get_for_model(target) if target is not None else None,
            object_id=str(target.pk) if target is not None else "",
            object_repr=str(target)[:200] if target is not None else "",
            changes=changes or {},
            detail=detail,
            ip_address=client_ip(request),
        )
