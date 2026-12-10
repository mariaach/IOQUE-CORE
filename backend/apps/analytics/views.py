from drf_spectacular.utils import extend_schema
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import VisitorStatsSerializer
from .services import get_visitor_stats


class VisitorStatsView(APIView):
    """Estadísticas públicas de solo lectura."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @extend_schema(
        responses={200: VisitorStatsSerializer},
        description="Devuelve el total de visitas, las visitas de hoy y los visitantes activos.",
    )
    def get(self, request):
        response = Response(get_visitor_stats())
        response["Cache-Control"] = "no-store"
        return response
