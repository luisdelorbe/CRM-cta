from rest_framework import serializers

from accounts.serializers import UserSummarySerializer

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor = UserSummarySerializer(read_only=True, allow_null=True)
    record_type = serializers.CharField(read_only=True, allow_null=True)
    record_id = serializers.CharField(source="object_id", read_only=True)
    record = serializers.CharField(source="object_repr", read_only=True)

    class Meta:
        model = AuditLog
        fields = ["id", "created_at", "actor", "action", "record_type", "record_id", "record", "changes", "detail", "ip_address"]

    def to_representation(self, entry):
        data = super().to_representation(entry)
        request = self.context.get("request")
        if request is None or not request.user.is_crm_admin:
            data.pop("ip_address")  # only Admins see where people connected from
        return data
