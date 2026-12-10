import hashlib
import hmac
import re
import secrets
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from .countries import UNKNOWN_COUNTRY, country_name, normalize_country
from .models import Visit, Visitor

VISITOR_COOKIE_NAME = "ioque_vid"
_TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
_STATS_CACHE_KEY = "analytics:visitors:v2"
_ACTIVITY_CACHE_PREFIX = "analytics:activity:"
TOP_COUNTRIES_LIMIT = 5


def _setting(name: str, default: int) -> int:
    try:
        return int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def stats_cache_seconds() -> int:
    return _setting("ANALYTICS_CACHE_SECONDS", 30)


def online_window_minutes() -> int:
    return _setting("ANALYTICS_ONLINE_WINDOW_MINUTES", 5)


def session_window_minutes() -> int:
    return _setting("ANALYTICS_SESSION_MINUTES", 30)


def activity_throttle_seconds() -> int:
    return _setting("ANALYTICS_ACTIVITY_THROTTLE_SECONDS", 60)


def get_visitor_token(request) -> tuple[str, bool]:
    """Devuelve (token, es_nuevo).

    El token es un valor aleatorio y opaco. Solo se guarda su HMAC-SHA256 en
    la base de datos, nunca el valor de la cookie ni datos de red.
    """

    token = request.COOKIES.get(VISITOR_COOKIE_NAME, "")
    if token and _TOKEN_RE.fullmatch(token):
        return token, False
    return secrets.token_hex(16), True


def hash_visitor_token(token: str) -> str:
    key = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(key, token.encode("utf-8"), hashlib.sha256).hexdigest()


def _activity_cache_key(visitor_hash: str) -> str:
    return f"{_ACTIVITY_CACHE_PREFIX}{visitor_hash}"


def invalidate_stats_cache() -> None:
    cache.delete(_STATS_CACHE_KEY)


def record_visit(visitor_hash: str, country: str = UNKNOWN_COUNTRY) -> bool:
    """Registra una visita si el visitante no tiene una sesión activa.

    Devuelve True cuando se crea una visita nueva. La operación se ejecuta en
    una transacción y bloquea la fila del visitante para evitar duplicados si
    llegan dos peticiones casi simultáneas. El país se guarda solo cuando se
    inicia la visita; si la sesión ya existía y no tenía país, se completa.
    """

    now = timezone.now()
    cutoff = now - timedelta(minutes=session_window_minutes())
    country = normalize_country(country)
    with transaction.atomic():
        visitor, created = Visitor.objects.select_for_update().get_or_create(
            visitor_hash=visitor_hash
        )
        if not created:
            Visitor.objects.filter(pk=visitor.pk).update(last_seen=now)

        active_visit = (
            Visit.objects.select_for_update()
            .filter(visitor=visitor, last_seen__gte=cutoff)
            .order_by("-last_seen")
            .first()
        )
        if active_visit is not None:
            update_fields = {"last_seen": now}
            if active_visit.country == UNKNOWN_COUNTRY and country != UNKNOWN_COUNTRY:
                update_fields["country"] = country
            Visit.objects.filter(pk=active_visit.pk).update(**update_fields)
            visit_created = False
        else:
            Visit.objects.create(
                visitor=visitor,
                started_at=now,
                last_seen=now,
                country=country,
            )
            visit_created = True

    cache.set(
        _activity_cache_key(visitor_hash),
        1,
        timeout=max(activity_throttle_seconds(), 1),
    )
    if visit_created:
        invalidate_stats_cache()
    return visit_created


def touch_activity(visitor_hash: str) -> None:
    """Mantiene al visitante como activo sin crear visitas nuevas."""

    if not visitor_hash:
        return
    throttle = max(activity_throttle_seconds(), 1)
    if not cache.add(_activity_cache_key(visitor_hash), 1, timeout=throttle):
        return

    now = timezone.now()
    cutoff = now - timedelta(minutes=session_window_minutes())
    with transaction.atomic():
        visitor = (
            Visitor.objects.select_for_update()
            .filter(visitor_hash=visitor_hash)
            .first()
        )
        if visitor is None:
            return
        Visitor.objects.filter(pk=visitor.pk).update(last_seen=now)
        active_visit = (
            Visit.objects.select_for_update()
            .filter(visitor=visitor, last_seen__gte=cutoff)
            .order_by("-last_seen")
            .first()
        )
        if active_visit is not None:
            Visit.objects.filter(pk=active_visit.pk).update(last_seen=now)


def _top_countries(identified) -> tuple[int, list[dict]]:
    """Países con más visitas y porcentaje sobre el total identificado.

    Se hacen dos consultas agregadas: una para el total identificado y el
    número de países, y otra agrupada por país limitada a cinco. Ambas se
    resuelven en PostgreSQL y se cachean con el resto de estadísticas.
    """

    totals = identified.aggregate(
        total=Count("id"),
        countries=Count("country", distinct=True),
    )
    identified_total = totals["total"] or 0

    rows = (
        identified.values("country")
        .annotate(visits=Count("id"))
        .order_by("-visits", "country")[:TOP_COUNTRIES_LIMIT]
    )

    top = []
    for row in rows:
        visits = row["visits"]
        percentage = (
            round(visits * 100 / identified_total, 2) if identified_total else 0.0
        )
        top.append(
            {
                "code": row["country"],
                "name": country_name(row["country"]),
                "visits": visits,
                "percentage": percentage,
            }
        )
    return totals["countries"] or 0, top


def get_visitor_stats(use_cache: bool = True) -> dict:
    """Estadísticas agregadas de visitas, con caché de corta duración."""

    if use_cache:
        cached = cache.get(_STATS_CACHE_KEY)
        if cached is not None:
            return cached

    now = timezone.now()
    today = timezone.localdate()
    tz = timezone.get_current_timezone()
    today_start = timezone.make_aware(datetime.combine(today, time.min), tz)
    today_end = today_start + timedelta(days=1)
    online_cutoff = now - timedelta(minutes=online_window_minutes())

    visit_stats = Visit.objects.aggregate(
        total=Count("id"),
        today=Count(
            "id",
            filter=Q(started_at__gte=today_start, started_at__lt=today_end),
        ),
    )
    online = Visitor.objects.filter(last_seen__gte=online_cutoff).count()

    identified = Visit.objects.exclude(country=UNKNOWN_COUNTRY)
    countries_count, top_countries = _top_countries(identified)

    data = {
        "total_visits": visit_stats["total"] or 0,
        "today_visits": visit_stats["today"] or 0,
        "online_visitors": online,
        "countries_count": countries_count,
        "top_countries": top_countries,
    }
    cache.set(
        _STATS_CACHE_KEY,
        data,
        timeout=max(stats_cache_seconds(), 1),
    )
    return data
