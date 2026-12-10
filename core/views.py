from django.db import DatabaseError, connection
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, viewsets
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .permissions import RecordPermission


@extend_schema(
    auth=[],
    responses={200: inline_serializer("Health", {"status": serializers.CharField()})},
    description="For load balancers and uptime checks. No sign-in needed.",
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    try:
        connection.ensure_connection()
    except DatabaseError:
        return Response({"status": "database unavailable"}, status=503)
    return Response({"status": "ok"})


class OwnedRecordViewSet(viewsets.ModelViewSet):
    """Base viewset for OwnedModel records.

    Lists and lookups only ever see records visible to the caller (others are a 404), and
    changes need the owner, the team lead or an Admin. Subclasses set ``queryset`` and
    ``serializer_class`` (a subclass of core.serializers.OwnedRecordSerializer), and usually add
    ``role_required(...)`` to ``permission_classes``.
    """

    permission_classes = [IsAuthenticated, RecordPermission]

    def get_queryset(self):
        return super().get_queryset().visible_to(self.request.user)
