from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser

from audit.models import AuditLog
from core.views import OwnedRecordViewSet

from . import registry
from .models import Document
from .serializers import DocumentSerializer


@extend_schema_view(
    list=extend_schema(parameters=[
        OpenApiParameter("record_type", str, description="With record_id: the documents attached to one record."),
        OpenApiParameter("record_id", int),
        OpenApiParameter("search", str, description="Part of the file name."),
    ]),
    create=extend_schema(description="Upload with multipart/form-data. Optional: description, team, owner, record_type + record_id."),
)
class DocumentViewSet(OwnedRecordViewSet):
    """Documents in central storage. You see your own, your teams', and those attached to records
    you can see. The owner, the team lead or an Admin can change or delete one.
    """

    queryset = Document.objects.select_related("record_type")
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        documents = super().get_queryset()
        params = self.request.query_params
        label, record_id = params.get("record_type"), params.get("record_id")
        if label or record_id:
            model = registry.get(label)
            if model is None or not (record_id or "").isdigit():
                raise ValidationError("Filter with a known record_type and a numeric record_id.")
            documents = documents.filter(record_type=ContentType.objects.get_for_model(model), record_id=record_id)
        if search := params.get("search", "").strip():
            documents = documents.filter(name__icontains=search)
        return documents

    def perform_destroy(self, document):
        stored = document.file
        document.delete()
        # Remove the stored file only once the delete is committed.
        transaction.on_commit(lambda: stored.storage.delete(stored.name))

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiResponse(OpenApiTypes.BINARY)})
    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        """The file itself, always as a download (never shown inline in the browser)."""
        document = self.get_object()
        AuditLog.record(AuditLog.Action.DOWNLOAD, target=document)
        response = FileResponse(
            document.file.open("rb"), as_attachment=True, filename=document.name, content_type=document.mime_type
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
