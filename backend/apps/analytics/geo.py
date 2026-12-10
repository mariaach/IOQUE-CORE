"""Identificación anónima del país de procedencia.

Cloudflare añade ``CF-IPCountry`` a las peticiones que atraviesan su red. Como
la cabecera puede falsificarse si se accede directamente al origen, solo se
acepta cuando la conexión directa al servidor proviene de un proxy de confianza
(los rangos oficiales de Cloudflare o los configurados en
``ANALYTICS_TRUSTED_PROXIES``). Nunca se lee, guarda ni registra la IP.
"""

from functools import lru_cache
from ipaddress import ip_address, ip_network

from django.conf import settings

from .countries import UNKNOWN_COUNTRY, normalize_country

# Rangos oficiales de Cloudflare (https://www.cloudflare.com/ips/).
CLOUDFLARE_NETWORKS = (
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)

# Proxies locales (nginx, cloudflared, balanceadores internos). El salto
# inmediato hacia nginx suele ser una dirección privada cuando Cloudflare
# llega a través de un túnel o de un proxy del propio servidor.
LOCAL_TRUSTED_NETWORKS = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "::1/128",
    "fc00::/7",
)

DEFAULT_TRUSTED_NETWORKS = CLOUDFLARE_NETWORKS + LOCAL_TRUSTED_NETWORKS

# Códigos especiales de Cloudflare que no representan un país real.
_CF_SPECIAL_CODES = frozenset({"XX", "T1"})


def _configured_networks() -> tuple[str, ...]:
    trusted = getattr(settings, "ANALYTICS_TRUSTED_PROXIES", None) or []
    if trusted:
        return tuple(trusted)
    if getattr(settings, "ANALYTICS_TRUST_CLOUDFLARE", True):
        return DEFAULT_TRUSTED_NETWORKS
    return ()


@lru_cache(maxsize=4)
def _parsed_networks(raw_networks: tuple[str, ...]) -> tuple:
    networks = []
    for value in raw_networks:
        try:
            networks.append(ip_network(value, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _peer_ip(request) -> str:
    """IP del salto inmediato, nunca la del visitante final.

    nginx sobrescribe ``X-Real-IP`` con ``$remote_addr``, por lo que un cliente
    no puede falsificarla cuando la petición atraviesa nuestro proxy. Sin nginx
    se usa ``REMOTE_ADDR``.
    """

    return (
        request.META.get("HTTP_X_REAL_IP")
        or request.META.get("REMOTE_ADDR")
        or ""
    ).strip()


def is_trusted_proxy(request) -> bool:
    """Indica si la petición llega desde Cloudflare o un proxy configurado."""

    networks = _parsed_networks(_configured_networks())
    if not networks:
        return False
    try:
        peer = ip_address(_peer_ip(request))
    except ValueError:
        return False
    return any(peer in network for network in networks)


def get_request_country(request) -> str:
    """Devuelve el código ISO del país o ``UNKNOWN`` sin persistir la IP."""

    raw = request.META.get("HTTP_CF_IPCOUNTRY", "")
    code = raw.strip().upper()
    if not code or code in _CF_SPECIAL_CODES:
        return UNKNOWN_COUNTRY
    if not is_trusted_proxy(request):
        return UNKNOWN_COUNTRY
    return normalize_country(code)
