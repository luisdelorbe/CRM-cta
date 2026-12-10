import hashlib
import mimetypes
import posixpath
import unicodedata

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from rest_framework import serializers

from core.serializers import OwnedRecordSerializer

from . import registry
from .models import Document


def clean_file_name(name):
    """Keep the name people see, minus folders and invisible control characters."""
    name = posixpath.basename(name.replace("\\", "/"))
    name = "".join(ch for ch in unicodedata.normalize("NFC", name) if unicodedata.category(ch)[0] != "C")
    return name.strip()[:255] or "file"


class DocumentSerializer(OwnedRecordSerializer):
    file = serializers.FileField(write_only=True, help_text="The file to upload (multipart/form-data).")
    record_type = serializers.CharField(
        required=False, allow_null=True,
        help_text="What the document is attached to, as app.model (e.g. accounts.team). Set on upload only.",
    )
    record_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            "id", "name", "description", "mime_type", "size", "sha256", "file", "download_url",
            "record_type", "record_id", *OwnedRecordSerializer.OWNED_FIELDS,
        ]
        read_only_fields = ["mime_type", "size", "sha256"]
        extra_kwargs = {"name": {"required": False, "help_text": "Defaults to the uploaded file's name."}}

    def get_fields(self):
        fields = super().get_fields()
        if isinstance(self.instance, Document):
            # After upload, the file and what it's attached to can't change (upload a new one instead).
            for name in ("file", "record_type", "record_id"):
                fields[name].read_only = True
        return fields

    def get_download_url(self, document) -> str:
        url = reverse("api:document-download", args=[document.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url

    def to_representation(self, document):
        data = super().to_representation(document)
        data["record_type"] = document.record_type and f"{document.record_type.app_label}.{document.record_type.model}"
        return data

    @staticmethod
    def _check_extension(name):
        extension = posixpath.splitext(name)[1].lower()
        if extension in settings.FILES_BLOCKED_EXTENSIONS:
            raise serializers.ValidationError(f"{extension} files aren't allowed.")

    def validate_file(self, upload):
        if upload.size > settings.FILES_MAX_UPLOAD_BYTES:
            raise serializers.ValidationError(
                f"The file is larger than {settings.FILES_MAX_UPLOAD_BYTES // (1024 * 1024)} MB."
            )
        self._check_extension(clean_file_name(upload.name))
        return upload

    def validate_name(self, name):
        name = clean_file_name(name)
        self._check_extension(name)
        return name

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is not None:
            return attrs
        label, record_id = attrs.pop("record_type", None), attrs.pop("record_id", None)
        if bool(label) != bool(record_id):
            raise serializers.ValidationError("Give both record_type and record_id, or neither.")
        if label:
            model = registry.get(label)
            if model is None:
                raise serializers.ValidationError(
                    {"record_type": f"Documents can't be attached to {label!r}. Allowed: {', '.join(registry.labels())}."}
                )
            user = self.context["request"].user
            if not model._default_manager.visible_to(user).filter(pk=record_id).exists():
                raise serializers.ValidationError({"record_id": "No such record, or you can't see it."})
            attrs["record_type"] = ContentType.objects.get_for_model(model)
            attrs["record_id"] = record_id
        return attrs

    def create(self, validated_data):
        upload = validated_data["file"]
        digest = hashlib.sha256()
        for chunk in upload.chunks():
            digest.update(chunk)
        upload.seek(0)
        name = validated_data.get("name") or clean_file_name(upload.name)
        validated_data.update(
            name=name,
            size=upload.size,
            sha256=digest.hexdigest(),
            # Guessed from the name: the type the browser sends is whatever the client says.
            mime_type=mimetypes.guess_type(name)[0] or "application/octet-stream",
        )
        return super().create(validated_data)
