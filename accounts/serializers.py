from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Team, TeamMembership

User = get_user_model()


class UserSummarySerializer(serializers.ModelSerializer):
    """A person, as shown in pickers and on records."""

    name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "name", "email", "is_active"]

    def get_name(self, user) -> str:
        return user.get_full_name() or user.email


class UserSerializer(UserSummarySerializer):
    roles = serializers.SerializerMethodField()
    teams = serializers.SerializerMethodField()

    class Meta(UserSummarySerializer.Meta):
        fields = UserSummarySerializer.Meta.fields + ["first_name", "last_name", "roles", "teams", "last_login"]
        # Name, email and roles come from Entra; only "active" can be changed in the CRM.
        read_only_fields = ["first_name", "last_name", "email", "last_login"]

    def get_roles(self, user) -> list[str]:
        return sorted(user.crm_roles)

    def get_teams(self, user) -> list[dict]:
        return [
            {"id": m.team_id, "name": m.team.name, "is_lead": m.is_lead}
            for m in user.team_memberships.select_related("team")
        ]


class MeSerializer(UserSerializer):
    is_admin = serializers.BooleanField(source="is_crm_admin")
    can_write = serializers.BooleanField()

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ["is_admin", "can_write"]


class TeamSerializer(serializers.ModelSerializer):
    member_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Team
        fields = ["id", "name", "description", "member_count", "created_at", "updated_at"]


class TeamMemberSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)
    user_id = serializers.PrimaryKeyRelatedField(source="user", queryset=User.objects.filter(is_active=True), write_only=True)

    class Meta:
        model = TeamMembership
        fields = ["user", "user_id", "is_lead", "created_at"]
        read_only_fields = ["created_at"]


class TeamMemberUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamMembership
        fields = ["is_lead"]
