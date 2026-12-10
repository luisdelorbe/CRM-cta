from django.contrib import admin

from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "team", "record_type", "record_id", "size", "created_at")
    list_filter = ("record_type", "team")
    search_fields = ("name", "sha256", "owner__email")
    readonly_fields = ("file", "name", "mime_type", "size", "sha256", "record_type", "record_id", "created_by", "created_at", "updated_at")
    fields = ("name", "description", "owner", "team", *readonly_fields[2:], "file")
    raw_id_fields = ("owner",)

    def has_add_permission(self, request):
        return False  # upload through the API, which checks size and file type
