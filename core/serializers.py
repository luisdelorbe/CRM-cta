from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from accounts.models import Team


class OwnedRecordSerializer(serializers.ModelSerializer):
    """Base serializer for OwnedModel records: checks who may set the owner and the team.

    * The owner defaults to the person creating the record.
    * You can only share a record with a team you belong to (Admins: any team).
    * Giving a record to someone else takes an Admin or the lead of the record's team, and the new
      owner must belong to that team.
    """

    owner = serializers.PrimaryKeyRelatedField(
        queryset=get_user_model().objects.filter(is_active=True), required=False
    )
    team = serializers.PrimaryKeyRelatedField(queryset=Team.objects.all(), required=False, allow_null=True)
    created_by = serializers.PrimaryKeyRelatedField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    OWNED_FIELDS = ["owner", "team", "created_by", "created_at", "updated_at"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user = self.context["request"].user
        instance = self.instance
        team = attrs["team"] if "team" in attrs else getattr(instance, "team", None)
        current_owner = instance.owner if instance else user
        owner = attrs.get("owner", current_owner)

        if "team" in attrs and team is not None and not user.is_crm_admin and not user.is_member_of(team):
            raise serializers.ValidationError({"team": "You can only share records with teams you belong to."})

        if owner != current_owner:
            if not (user.is_crm_admin or (team is not None and user.leads_team(team))):
                raise PermissionDenied("Only an Admin or the record's team lead can give it to someone else.")
            if team is not None and not owner.is_member_of(team):
                raise serializers.ValidationError({"owner": "The new owner must belong to the record's team."})

        attrs["owner"] = owner
        return attrs

    def create(self, validated_data):
        validated_data["created_by"] = self.context["request"].user
        return super().create(validated_data)
