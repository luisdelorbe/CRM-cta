import posixpath
import uuid

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import OwnedModel, OwnedQuerySet

from . import registry


def storage_path(document, filename):
    """Stored under a random name: the original file name is only kept in the database."""
    extension = posixpath.splitext(filename)[1].lower()[:10]
    return f"documents/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{extension}"


class DocumentQuerySet(OwnedQuerySet):
    def visibility_filter(self, user):
        """Your own documents, your teams' documents, and documents on any record you can see."""
        condition = super().visibility_filter(user)
        if condition is None:
            return None
        for model in registry.models():
            condition |= Q(
                record_type=ContentType.objects.get_for_model(model),
                record_id__in=model._default_manager.visible_to(user).values("pk"),
            )
        return condition


class Document(OwnedModel):
    """A file stored by the CRM, optionally attached to a record (a team today; deals, accounts,
    products and orders as those modules arrive).

    Files are never synced to anyone's computer: they're uploaded to central storage and
    downloaded through the API after a permission check.
    """

    file = models.FileField(upload_to=storage_path, max_length=255)
    name = models.CharField(max_length=255, help_text="The original file name, shown to people.")
    mime_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField(help_text="Bytes.")
    sha256 = models.CharField(max_length=64, help_text="Fingerprint of the content, to spot duplicates.")
    description = models.TextField(blank=True)

    record_type = models.ForeignKey(ContentType, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    record_id = models.PositiveBigIntegerField(null=True, blank=True)
    record = GenericForeignKey("record_type", "record_id")

    objects = DocumentQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["record_type", "record_id"], name="document_record_idx")]

    def __str__(self):
        return self.name
