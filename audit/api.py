from datetime import datetime, time

from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from .models import AuditLog
from .serializers import AuditLogSerializer


def content_type_for(label):
    """'files.document' -> ContentType, or a 400."""
    app_label, _, model = (label or "").lower().partition(".")
    try:
        return ContentType.objects.get_by_natural_key(app_label, model)
    except ContentType.DoesNotExist:
        raise ValidationError({"record_type": f"Unknown record type {label!r}. Use app.model, e.g. files.document."})


def _moment(value, name, end_of_day=False):
    if not value:
        return None
    moment = parse_datetime(value)
    if moment is None and (day := parse_date(value)):
        moment = datetime.combine(day, time.max if end_of_day else time.min)
    if moment is None:
        raise ValidationError({name: "Use a date (2026-12-31) or a date and time (ISO 8601)."})
    return timezone.make_aware(moment) if timezone.is_naive(moment) else moment


@extend_schema(parameters=[
    OpenApiParameter("record_type", str, description="e.g. files.document. With record_id, the history of one record."),
    OpenApiParameter("record_id", str),
    OpenApiParameter("actor", int, description="Admins only: who did it (user id)."),
    OpenApiParameter("action", str, enum=AuditLog.Action.values),
    OpenApiParameter("since", str, description="Date or ISO date-time."),
    OpenApiParameter("until", str, description="Date or ISO date-time (a date includes the whole day)."),
])
class AuditLogViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Who did what, and when. Newest first.

    Admins can browse everything. Everyone else can read the history of one record they can
    see, by passing record_type and record_id (for a "History" tab on a record's page).
    """

    queryset = AuditLog.objects.all()  # narrowed in get_queryset
    serializer_class = AuditLogSerializer

    def get_queryset(self):
        params = self.request.query_params
        user = self.request.user
        entries = AuditLog.objects.select_related("actor", "content_type")

        if self.action == "retrieve":
            if not user.is_crm_admin:
                raise PermissionDenied("Only Admins can open single audit entries.")
            return entries

        record_type, record_id = params.get("record_type"), params.get("record_id")
        if record_id and not record_id.isdigit():
            raise ValidationError({"record_id": "Must be a number."})
        if record_type:
            content_type = content_type_for(record_type)
            entries = entries.filter(content_type=content_type)
            if record_id:
                entries = entries.filter(object_id=record_id)

        if not user.is_crm_admin:
            if not (record_type and record_id):
                raise PermissionDenied(
                    "Only Admins can browse the whole audit log. Ask for one record's history with record_type and record_id."
                )
            manager = content_type.model_class()._default_manager
            if not hasattr(manager, "visible_to") or not manager.visible_to(user).filter(pk=record_id).exists():
                raise NotFound("No such record.")
        elif actor := params.get("actor"):
            entries = entries.filter(actor_id=actor)

        if action := params.get("action"):
            entries = entries.filter(action=action)
        if since := _moment(params.get("since"), "since"):
            entries = entries.filter(created_at__gte=since)
        if until := _moment(params.get("until"), "until", end_of_day=True):
            entries = entries.filter(created_at__lte=until)
        return entries
