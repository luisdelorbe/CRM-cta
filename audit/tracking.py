"""Automatic "who changed what" for registered models.

    from audit.tracking import track
    track(Deal)                          # in the module's AppConfig.ready()
    track(User, exclude=["password"])    # leave out secrets and noisy fields

Every create, update and delete of a tracked model then writes an AuditLog entry with the
changed fields, the user of the current request and their IP. Entries are written in the same
database transaction as the change, so a rolled-back change leaves no entry behind.

Bulk operations (QuerySet.update(), bulk_create(), QuerySet.delete() on large sets) bypass Django
signals: avoid them for tracked models, or write the entries yourself with AuditLog.record().
"""
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models.fields.files import FieldFile
from django.db.models.signals import post_delete, post_save, pre_save

_tracked = {}


def track(model, exclude=()):
    fields = [f for f in model._meta.concrete_fields if f.name not in exclude and f.attname not in exclude]
    _tracked[model] = fields
    uid = model._meta.label
    pre_save.connect(_remember_old_values, sender=model, weak=False, dispatch_uid=f"audit-pre-{uid}")
    post_save.connect(_record_save, sender=model, weak=False, dispatch_uid=f"audit-save-{uid}")
    post_delete.connect(_record_delete, sender=model, weak=False, dispatch_uid=f"audit-delete-{uid}")


def is_tracked(model):
    return model in _tracked


def _json_value(value):
    if isinstance(value, FieldFile):
        return value.name or None
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def _snapshot(instance):
    return {f.attname: _json_value(f.value_from_object(instance)) for f in _tracked[type(instance)]}


def _remember_old_values(sender, instance, raw=False, **kwargs):
    instance._audit_before = None
    if raw or instance._state.adding or instance.pk is None:
        return
    old = sender._base_manager.filter(pk=instance.pk).first()
    instance._audit_before = _snapshot(old) if old else None


def _record_save(sender, instance, created, raw=False, **kwargs):
    from .models import AuditLog

    if raw:  # loading fixtures
        return
    after = _snapshot(instance)
    if created:
        changes = {k: [None, v] for k, v in after.items() if v not in (None, "", [], {})}
        AuditLog.record(AuditLog.Action.CREATE, target=instance, changes=changes)
        return
    before = getattr(instance, "_audit_before", None) or {}
    changes = {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
    if changes:
        AuditLog.record(AuditLog.Action.UPDATE, target=instance, changes=changes)
    instance._audit_before = None


def _record_delete(sender, instance, **kwargs):
    from .models import AuditLog

    before = _snapshot(instance)
    AuditLog.record(
        AuditLog.Action.DELETE, target=instance, changes={k: [v, None] for k, v in before.items() if v is not None}
    )
