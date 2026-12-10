from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import RetrieveAPIView
from rest_framework.response import Response

from core.permissions import AdminWriteOtherwiseRead

from .models import Team, TeamMembership
from .serializers import (
    MeSerializer,
    TeamMemberSerializer,
    TeamMemberUpdateSerializer,
    TeamSerializer,
    UserSerializer,
)

User = get_user_model()


class MeView(RetrieveAPIView):
    """The signed-in user: profile, roles, teams and what they're allowed to do.

    The frontend calls this right after sign-in to decide which menus to show.
    """

    serializer_class = MeSerializer

    def get_object(self):
        return self.request.user


@extend_schema(parameters=[
    OpenApiParameter("search", str, description="Part of a name or email."),
    OpenApiParameter("team", int, description="Only members of this team."),
    OpenApiParameter("role", str, description="Only users with this CRM role."),
    OpenApiParameter("include_inactive", bool, description="Admins only: include deactivated users."),
])
class UserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """People in the CRM. Everyone can list them (for owner pickers); Admins can deactivate them.

    Users are created by their first sign-in. Name, email and roles come from Entra, so the only
    field that can be changed here is `is_active`. Deactivating someone blocks their next API call.
    """

    queryset = User.objects.all()  # narrowed in get_queryset
    serializer_class = UserSerializer
    permission_classes = [AdminWriteOtherwiseRead]
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        params = self.request.query_params
        users = User.objects.prefetch_related("groups").order_by("first_name", "last_name", "email")
        if not (self.request.user.is_crm_admin and params.get("include_inactive") in {"1", "true"}):
            users = users.filter(is_active=True)
        if search := params.get("search", "").strip():
            users = users.filter(Q(first_name__icontains=search) | Q(last_name__icontains=search) | Q(email__icontains=search))
        if team := params.get("team"):
            users = users.filter(team_memberships__team_id=team)
        if role := params.get("role"):
            users = users.filter(groups__name=role)
        return users.distinct()

    def perform_update(self, serializer):
        if set(self.request.data) - {"is_active"}:
            raise ValidationError("Only is_active can be changed here; name, email and roles come from Entra.")
        if serializer.instance == self.request.user and serializer.validated_data.get("is_active") is False:
            raise ValidationError("You can't deactivate yourself.")
        serializer.save()


class TeamViewSet(viewsets.ModelViewSet):
    """Teams share records. Everyone can see the list of teams; only Admins manage them."""

    serializer_class = TeamSerializer
    permission_classes = [AdminWriteOtherwiseRead]

    def get_queryset(self):
        return Team.objects.annotate(member_count=Count("memberships")).order_by("name")

    def perform_create(self, serializer):
        instance = serializer.save()
        instance.member_count = 0

    def destroy(self, request, *args, **kwargs):
        team = self.get_object()
        try:
            with transaction.atomic():
                team.delete()  # memberships go with it; records that point at it block the delete
        except ProtectedError:
            return Response(
                {"detail": "This team still has records. Move them to another team first."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(methods=["get"], responses=TeamMemberSerializer(many=True))
    @extend_schema(methods=["post"], request=TeamMemberSerializer, responses=TeamMemberSerializer)
    @action(detail=True, methods=["get", "post"])
    def members(self, request, pk=None):
        """List the team's members, or (Admins) add someone."""
        team = self.get_object()
        if request.method == "GET":
            memberships = team.memberships.select_related("user").order_by("-is_lead", "user__first_name")
            return Response(TeamMemberSerializer(memberships, many=True).data)
        serializer = TeamMemberSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                membership = serializer.save(team=team)
        except IntegrityError:
            raise ValidationError({"user_id": "This person is already in the team."})
        return Response(TeamMemberSerializer(membership).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        methods=["patch"], request=TeamMemberUpdateSerializer, responses=TeamMemberSerializer,
        parameters=[OpenApiParameter("user_id", OpenApiTypes.INT, OpenApiParameter.PATH)],
    )
    @extend_schema(methods=["delete"], parameters=[OpenApiParameter("user_id", OpenApiTypes.INT, OpenApiParameter.PATH)])
    @action(detail=True, methods=["patch", "delete"], url_path=r"members/(?P<user_id>\d+)")
    def member(self, request, pk=None, user_id=None):
        """(Admins) Make someone team lead or not, or remove them from the team."""
        team = self.get_object()
        if not request.user.is_crm_admin:
            raise PermissionDenied(AdminWriteOtherwiseRead.message)
        membership = get_object_or_404(TeamMembership, team=team, user_id=user_id)
        if request.method == "DELETE":
            membership.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        serializer = TeamMemberUpdateSerializer(membership, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(TeamMemberSerializer(membership).data)
