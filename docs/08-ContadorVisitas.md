# Contador de visitas del footer

Implementación de analítica anónima y del contador premium integrado en el footer de IOQUE.

## Arquitectura

- App Django: `apps.analytics`
- Modelos: `Visitor` y `Visit`
- Endpoint público de solo lectura: `GET /api/analytics/visitors/`
- Componente frontend: `.visitor-counter` en `templates/index.html`, lógica en `static/js/app.js`
- Estilos: sección `FOOTER PREMIUM` de `static/css/style.css`

No se creó una aplicación nueva de frontend ni se modificaron header, banner, catálogo,
carrito, WhatsApp ni rutas existentes.

## Cómo se registran las visitas

`VisitorTrackingMiddleware` se ejecuta después de la vista:

1. Solo procesa peticiones `GET` con respuesta correcta.
2. Ignora `/static/`, `/media/`, `/admin/`, `/favicon.ico` y páginas de error.
3. Ignora bots conocidos por `User-Agent` (Googlebot, Bingbot, herramientas de
   monitorización, `curl`, `wget`, previsualizadores sociales, etc.).
4. Solo las respuestas `text/html` crean una visita. Las llamadas a la API no
   incrementan el contador; únicamente mantienen la actividad del visitante.
5. El visitante se identifica con una cookie opaca `ioque_vid` (32 hex, HttpOnly,
   SameSite=Lax). En PostgreSQL solo se guarda un HMAC-SHA256 del token.

### Ventana de sesión

Una visita se reutiliza mientras el visitante tenga actividad dentro de
`ANALYTICS_SESSION_MINUTES` (30 por defecto). Recargar la página durante ese
periodo no crea filas nuevas. Pasada la ventana, la siguiente visita crea una
nueva fila histórica.

### Visitantes en línea

`online_visitors` cuenta visitantes con `last_seen` dentro de
`ANALYTICS_ONLINE_WINDOW_MINUTES` (5 por defecto). El frontend consulta la API
cada 60 segundos; esa consulta también mantiene la actividad, por lo que el
indicador "En línea" es real y no un valor simulado.

### País de procedencia

Cada visita guarda su país en `Visit.country`:

1. Se lee la cabecera `CF-IPCountry` que añade Cloudflare.
2. Solo se acepta si la conexión directa al servidor proviene de un proxy de
   confianza: los rangos oficiales de Cloudflare, redes privadas de proxies
   locales (nginx, `cloudflared`, balanceadores internos) o los CIDR
   configurados en `ANALYTICS_TRUSTED_PROXIES`. nginx sobrescribe `X-Real-IP`
   con el salto inmediato, de modo que un cliente externo no puede falsificarla.
3. El código se normaliza a ISO 3166-1 alpha-2. Códigos especiales de Cloudflare
   (`XX`, `T1`) o valores inválidos se guardan como `UNKNOWN`.
4. Nunca se almacena la IP ni se consulta un servicio externo de geolocalización.

Si la primera petición de una sesión no trae país y una posterior sí, la misma
visita se completa con el código identificado sin crear filas adicionales.

## Modelo de datos

### `Visitor`

| Campo | Tipo | Uso |
|---|---|---|
| `visitor_hash` | `CharField(64, unique)` | HMAC del token de cookie |
| `first_seen` | `DateTimeField` | Primera actividad |
| `last_seen` | `DateTimeField` | Cálculo de visitantes en línea |

### `Visit`

| Campo | Tipo | Uso |
|---|---|---|
| `visitor` | FK a `Visitor` | Visitante anónimo |
| `started_at` | `DateTimeField` | Inicio de la visita/sesión |
| `last_seen` | `DateTimeField` | Última actividad de la sesión |
| `country` | `CharField(7, index)` | ISO 3166-1 alpha-2 o `UNKNOWN` |

No se almacenan IPs, user-agents, referrers ni datos personales.

### Top 5 países

La API agrupa las visitas por `country`, excluye `UNKNOWN`, ordena de mayor a
menor y limita a cinco. El porcentaje se calcula sobre el total de visitas con
país identificado, no sobre el total histórico. `countries_count` cuenta los
países distintos identificados.

## API

```
GET /api/analytics/visitors/
```

Respuesta:

```json
{
  "total_visits": 12845,
  "today_visits": 128,
  "online_visitors": 3,
  "countries_count": 18,
  "top_countries": [
    {
      "code": "CO",
      "name": "Colombia",
      "visits": 8420,
      "percentage": 65.55
    }
  ]
}
```

- Solo admite `GET`; otros métodos responden `405`.
- `total_visits`: total histórico de visitas/sesiones.
- `today_visits`: visitas iniciadas hoy según `TIME_ZONE` de Django.
- `online_visitors`: visitantes activos en la ventana configurada.
- `countries_count`: países distintos con visitas identificadas.
- `top_countries`: cinco países con más visitas y su porcentaje sobre las
  visitas identificadas. `UNKNOWN` nunca aparece.
- La consulta se agrega en PostgreSQL y se cachea `ANALYTICS_CACHE_SECONDS`
  segundos (30 por defecto). La caché se invalida al crear una visita nueva.
- Los campos anteriores se conservan para no romper integraciones existentes.

## Configuración

Variables opcionales en `.env`:

```env
ANALYTICS_SESSION_MINUTES=30
ANALYTICS_ONLINE_WINDOW_MINUTES=5
ANALYTICS_CACHE_SECONDS=30
ANALYTICS_ACTIVITY_THROTTLE_SECONDS=60
ANALYTICS_VISITOR_COOKIE_MAX_AGE=31536000
ANALYTICS_COOKIE_SECURE=True
ANALYTICS_TRUST_CLOUDFLARE=True
# Opcional: CIDR separados por comas (túnel o proxy propio).
# Si está vacío se usan los rangos oficiales de Cloudflare.
ANALYTICS_TRUSTED_PROXIES=
```

En desarrollo por HTTP se puede usar `ANALYTICS_COOKIE_SECURE=False`. En
producción con HTTPS debe permanecer en `True`.

La geolocalización requiere que el sitio se sirva a través de Cloudflare. Si se
usa un túnel (`cloudflared`) u otro proxy, añadir su CIDR a
`ANALYTICS_TRUSTED_PROXIES`; de lo contrario las visitas quedarán como
`UNKNOWN` y no aparecerán en el Top 5.

## Despliegue

1. Reconstruir la imagen para incluir el código nuevo:

   ```bash
   docker compose build django
   docker compose up -d django nginx
   ```

   El `entrypoint.sh` ejecuta `migrate` y `collectstatic` automáticamente. Las
   migraciones de la app son `analytics.0001_initial` y
   `analytics.0002_visit_country`; esta última conserva las visitas históricas
   y las marca como `UNKNOWN` hasta que se identifiquen nuevas.

2. Si se despliega sin reconstruir la imagen, ejecutar manualmente:

   ```bash
   docker compose exec django python manage.py migrate analytics
   docker compose exec django python manage.py collectstatic --noinput
   ```

3. Verificar el endpoint:

   ```bash
   curl -s https://<dominio>/api/analytics/visitors/
   ```

4. Abrir el sitio, recargar y comprobar que `total_visits` no aumenta dentro de
   la misma sesión. Abrir en otro navegador/perfil y comprobar que sí aumenta.

## Pruebas

```bash
docker compose exec django python manage.py test apps.analytics -v 2
```

Las pruebas cubren:

- Registro de la primera visita y cookie anónima.
- No duplicación al recargar la misma sesión.
- Visitantes distintos.
- Ignorar bots y user-agents vacíos.
- Nueva visita tras expirar la ventana de sesión.
- Endpoint de estadísticas y método no permitido.
- Visitas de hoy con la zona horaria configurada.
- Visitantes en línea según actividad reciente.
- País guardado solo desde un proxy de confianza.
- Códigos inválidos o especiales convertidos a `UNKNOWN`.
- Top 5 ordenado, limitado y sin `UNKNOWN`.
- Porcentajes calculados sobre visitas identificadas.
- Compatibilidad del endpoint anterior.

## Notas de privacidad

- No se guardan direcciones IP ni se envían a la base de datos.
- No se usan servicios externos de analítica ni cookies de terceros.
- La cookie `ioque_vid` es opaca y solo sirve para no duplicar visitas.
- El contador no afecta autenticación, carrito ni pagos.
