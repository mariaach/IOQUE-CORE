import re

from django.conf import settings

from .geo import get_request_country
from .services import (
    VISITOR_COOKIE_NAME,
    get_visitor_token,
    hash_visitor_token,
    record_visit,
    touch_activity,
)

# Rutas que no representan una visita al sitio.
SKIP_PREFIXES = (
    "/static/",
    "/media/",
    "/admin/",
    "/favicon.ico",
)

# Firmas de bots, crawlers, previsualizadores sociales y herramientas de
# monitorización. Se mantiene deliberadamente conservador para no bloquear
# navegadores reales.
BOT_USER_AGENT_RE = re.compile(
    r"(?:googlebot|bingbot|yandex(?:bot|images)|duckduckbot|baiduspider|"
    r"applebot|petalbot|semrushbot|ahrefsbot|mj12bot|dotbot|crawler|spider|slurp|"
    r"facebookexternalhit|whatsapp|telegrambot|discordbot|twitterbot|linkedinbot|"
    r"slackbot|skypeuripreview|embedly|pinterest|quora link preview|"
    r"headlesschrome|lighthouse|pagespeed|gtmetrix|pingdom|uptime|"
    r"statuscake|monitor(?:ing)?|curl/|wget/|python-requests|"
    r"go-http-client|okhttp|axios|httpclient|java/)",
    re.IGNORECASE,
)


def is_bot(user_agent: str) -> bool:
    if not user_agent:
        return True
    return BOT_USER_AGENT_RE.search(user_agent) is not None


def is_html_response(response) -> bool:
    content_type = response.get("Content-Type", "")
    return content_type.split(";", 1)[0].strip().lower() == "text/html"


class VisitorTrackingMiddleware:
    """Registra visitas reales y actividad reciente de visitantes anónimos.

    - Solo cuenta respuestas HTML GET correctas fuera del admin y los estáticos.
    - Las peticiones a la API no crean visitas, pero sí mantienen la actividad
      del visitante para poder calcular "en línea".
    - Los bots conocidos se ignoran.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if request.method != "GET" or response.status_code >= 400:
            return response

        path = request.path_info or request.path
        if any(path.startswith(prefix) for prefix in SKIP_PREFIXES):
            return response

        user_agent = request.META.get("HTTP_USER_AGENT", "")
        if is_bot(user_agent):
            return response

        token, is_new = get_visitor_token(request)
        visitor_hash = hash_visitor_token(token)

        if is_html_response(response):
            record_visit(visitor_hash, get_request_country(request))
        else:
            touch_activity(visitor_hash)

        if is_new:
            response.set_cookie(
                VISITOR_COOKIE_NAME,
                token,
                max_age=int(
                    getattr(settings, "ANALYTICS_VISITOR_COOKIE_MAX_AGE", 60 * 60 * 24 * 365)
                ),
                path="/",
                secure=bool(getattr(settings, "ANALYTICS_COOKIE_SECURE", not settings.DEBUG)),
                httponly=True,
                samesite="Lax",
            )

        return response
