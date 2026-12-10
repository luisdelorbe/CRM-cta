"""Which kinds of record documents can be attached to.

    from files import registry
    registry.register("crm.Deal")   # in the module's AppConfig.ready()

A registered model's default manager needs a ``visible_to(user)`` method (OwnedModel has one):
a document attached to a record is visible to everyone who can see that record.
"""
from django.apps import apps

_attachable = {}


def register(model):
    if isinstance(model, str):
        model = apps.get_model(model)
    if not hasattr(model._default_manager, "visible_to"):
        raise TypeError(f"{model._meta.label} needs a manager with visible_to(user) to accept documents.")
    _attachable[model._meta.label_lower] = model


def get(label):
    return _attachable.get((label or "").lower())


def labels():
    return sorted(_attachable)


def models():
    return list(_attachable.values())
