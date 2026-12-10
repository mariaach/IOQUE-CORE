from django.db import models
from django.utils import timezone

from .countries import UNKNOWN_COUNTRY


class Visitor(models.Model):
    """Visitante anónimo identificado mediante un hash del token de su cookie.

    No se almacenan IPs, user-agents ni ningún otro dato personal. `last_seen`
    permite calcular cuántos visitantes han estado activos recientemente.
    """

    visitor_hash = models.CharField(
        max_length=64,
        unique=True,
        verbose_name="identificador anónimo",
    )
    first_seen = models.DateTimeField(auto_now_add=True, verbose_name="primera visita")
    last_seen = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="última actividad",
    )

    class Meta:
        verbose_name = "visitante"
        verbose_name_plural = "visitantes"
        indexes = [
            models.Index(fields=["last_seen"]),
        ]

    def __str__(self) -> str:
        return self.visitor_hash[:12]


class Visit(models.Model):
    """Visita o sesión anónima.

    Se crea una fila cuando un visitante llega al sitio y no tiene una visita
    activa. Las recargas dentro de la ventana de sesión reutilizan la misma
    fila, de modo que no se inflan las estadísticas.
    """

    visitor = models.ForeignKey(
        Visitor,
        on_delete=models.CASCADE,
        related_name="visits",
        verbose_name="visitante",
    )
    started_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="inicio",
    )
    last_seen = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name="última actividad",
    )
    country = models.CharField(
        max_length=7,
        default=UNKNOWN_COUNTRY,
        db_index=True,
        verbose_name="país",
        help_text="Código ISO 3166-1 alpha-2 o UNKNOWN si no se pudo identificar.",
    )

    class Meta:
        verbose_name = "visita"
        verbose_name_plural = "visitas"
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["started_at"]),
            models.Index(fields=["visitor", "last_seen"]),
        ]

    def __str__(self) -> str:
        return f"visita {self.pk} · {self.started_at:%Y-%m-%d %H:%M}"
