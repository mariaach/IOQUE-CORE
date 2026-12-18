# 10 — Contexto de sesión y pendientes

> Nota de traspaso para retomar el trabajo en IOQUE Artesanías.
> Última actualización: **2026-12-17**

---

## 1. Qué es el proyecto

Tienda online de llaveros artesanales de razas de perro (IOQUE Artesanías).

- **Stack:** Django + Django REST Framework + PostgreSQL + Nginx + ImageKit (thumbnails) + R2 de Cloudflare para media.
- **Pagos:** Nequi (QR + push) y Tarjeta (Stripe).
- **Categorías:** mascotas (keychains de razas) y religión (relicarios).

---

## 2. Infraestructura

### Local (desarrollo)
- Repo: `/home/bayron/Documents/PROYECTOS/IOQUE/IOQUE-CORE`
- Docker Compose con 3 servicios: `django` (container `ioque_django`), `nginx` (`ioque_nginx`), `postgres` (`ioque_postgres`).
- El código Django va **dentro de la imagen**: tras cambiar código hay que `docker compose build django` o `docker cp` + reinicio.

### Producción
- Host: `ubuntu@132.145.204.8` (Oracle Cloud)
- Repo en servidor: `~/IOQUE/core`
- Base de datos: `ioque_catalog`, usuario `ioque`
- SSH key: `/home/bayron/Documents/CLOUD/OracleCloud/ssh-key-2026-07-18.key`
  ```bash
  SSH="ssh -i /home/bayron/Documents/CLOUD/OracleCloud/ssh-key-2026-07-18.key -o IdentitiesOnly=yes ubuntu@132.145.204.8"
  ```
- Contenedores: `ioque_django`, `ioque_nginx`, `ioque_postgres` (igual que local).
- Media en R2: bucket `ioqueartesanias`, dominio público `https://media.ioqueartesanias.com`.

---

## 3. Estado actual (qué está funcionando)

- **Galería de 6 imágenes por producto** estandarizada: 29 productos × 6 = 174 filas; 183 imágenes en producción.
- **Story-grid** de 3 razas (Akita Inu, Bulldog Inglés, Cane Corso) con video de fondo en loop silenciado + modal de historia reproducible con controles.
- **Videos en R2** normalizados: `videos/akita-inu.mp4`, `videos/bulldog-ingles.mp4`, `videos/cane-corso.mp4`.
- **Pago Nequi** funcionando (ver sección 6 sobre el fix de CSRF).
- **Redes sociales** del hero/footer agrandadas y con mayor contraste.

---

## 4. Galería de imágenes — orden canónico

Las imágenes de producto se ordenan por el campo `ProductImage.sort_order` (0–5).
El orden lo define la lista `LAYOUT` en:
`backend/apps/catalog/products/management/commands/import_standardized_images.py`

### Orden actual (cambiado el 2026-12-17)

| sort_order | Tipo | Etiqueta |
|---|---|---|
| 0 | `KEYCHAIN_REAL` | Llavero real |
| 1 | `REAL` | Real (diseño principal) |
| 2 | `KEYCHAIN` | Llavero |
| 3 | `KEYCHAIN_HAND` | Llavero en mano |
| 4 | `KEYCHAIN_USED` | Llavero en uso |
| 5 | `KEYCHAIN_DIMENSION` | Dimensiones |

> Antes el orden era `REAL, KEYCHAIN, KEYCHAIN_HAND, KEYCHAIN_USED, KEYCHAIN_DIMENSION, KEYCHAIN_REAL`.
> Se movió `KEYCHAIN_REAL` (el archivo `3-img-<Raza>-keychain-real.jpg` / `keychain.jpg`) a la primera posición.

### Tipos de imagen disponibles (`ProductImage.ImageType`)
`REAL`, `KEYCHAIN`, `KEYCHAIN_HAND`, `KEYCHAIN_USED`, `KEYCHAIN_DIMENSION`, `KEYCHAIN_REAL`, `DETAIL`, `PACKAGE`.

### Dónde se reordena
- El carrusel (`backend/static/js/app.js`, función `openGallery`) ordena por `sort_order`.
- El serializador devuelve las imágenes ordenadas por el `Meta.ordering = ["sort_order"]` del modelo.
- La miniatura de la tarjeta en el listado usa `REAL` (por tipo, no por orden) — no cambia con el reorder de la galería.

---

## 5. Pendiente inmediato (⚠️ a medio hacer)

**Cambio de orden de galería (`KEYCHAIN_REAL` primero):**

- ✅ Aplicado en la **BD de producción** (renumeración de `sort_order`, sin re-subir imágenes a R2). Efecto visible ya.
- ✅ Código `LAYOUT` + docstring actualizados en el repo local.
- ❌ **NO commiteado** todavía. El archivo modificado es:
  `backend/apps/catalog/products/management/commands/import_standardized_images.py`
- ❌ El contenedor de producción aún tiene la versión **anterior** de `import_standardized_images.py` (no afecta al orden actual porque vive en la BD, pero sí si se re-corre la importación).

### Para cerrarlo
```bash
cd ~/IOQUE/core   # repo local
git add backend/apps/catalog/products/management/commands/import_standardized_images.py
git commit -m "Galería: KEYCHAIN_REAL como primera imagen"
git push
```
Y en el servidor (cuando toque desplegar):
```bash
cd ~/IOQUE/core
git pull
docker compose build django && docker compose up -d --no-deps --force-recreate django
```

---

## 6. Fix de Nequi (CSRF con sesión de admin) — ya resuelto

**Síntoma:** `❌ Error al crear el pedido` al pagar con Nequi con el carrito lleno.
**Causa:** `OrderViewSet` usaba `SessionAuthentication` (default de DRF). Con sesión de admin abierta en el navegador, DRF exige token CSRF en el `POST /api/orders/` y el frontend público no lo envía → 403.
**Fix:** en `backend/apps/orders/views.py`:
```python
class OrderViewSet(viewsets.GenericViewSet):
    authentication_classes = []
    permission_classes = [AllowAny]
```
- Desplegado en producción (commit `ab54d5f`).
- Prueba de regresión añadida: `OrderCreateWithAdminSessionTests` en `backend/apps/orders/tests.py`.

---

## 7. Procedimiento de despliegue a producción

1. (Recomendado) Backup de BD:
   ```bash
   mkdir -p ~/IOQUE/backups
   docker exec ioque_postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
     | gzip > ~/IOQUE/backups/ioque_pre_$(date +%Y%m%d_%H%M%S).sql.gz
   ```
2. Preflight:
   ```bash
   docker exec ioque_django python manage.py makemigrations --check
   docker exec ioque_django python manage.py migrate --plan
   ```
3. `git pull` en el servidor.
4. Rebuild + recreate solo Django (el entrypoint corre migraciones, collectstatic y seeds):
   ```bash
   docker compose build django
   docker compose up -d --no-deps --force-recreate django
   ```
5. Recrear nginx **solo si** cambió `docker/nginx/default.conf` (está montado como archivo individual):
   ```bash
   docker compose up -d --no-deps --force-recreate nginx
   ```
6. Verificar: `docker compose logs -f --tail=120 django` hasta ver `IOQUE está listo`, y `docker ps`.

> El sitio puede dar 502 ~1 min mientras corre el entrypoint.

---

## 8. Comandos útiles

- Importar galería estandarizada (idempotente):
  ```bash
  docker exec ioque_django python manage.py import_standardized_images --dry-run
  docker exec ioque_django python manage.py import_standardized_images
  docker exec ioque_django python manage.py import_standardized_images --sku KEY-000078
  ```
- Subir videos a R2 (idempotente): `python manage.py upload_videos`
- Tests: `docker exec ioque_django python manage.py test apps.orders apps.payments`

---

## 9. Archivos clave

| Archivo | Rol |
|---|---|
| `backend/static/js/app.js` | Checkout, polling Nequi, lightbox de galería, story-grid |
| `backend/apps/orders/{views,serializers,models,services}.py` | Creación de pedidos, totales, tokens |
| `backend/apps/payments/{views,services}.py` | Pago Nequi (QR/push) |
| `backend/apps/catalog/products/models.py` | `Product`, `ProductImage` (`sort_order`, `type`) |
| `backend/apps/catalog/products/serializers.py` | Serialización de imágenes |
| `backend/apps/catalog/products/management/commands/import_standardized_images.py` | **Orden canónico (`LAYOUT`)** + importación |
| `backend/config/urls.py` | Inyecta `story_videos` en el contexto (usa `default_storage.url()`) |
| `docker/nginx/default.conf` | CSP con `media-src 'self' https://media.ioqueartesanias.com` |
| `backend/config/settings.py` | Storage R2 / entorno |
| `.env` | Credenciales Nequi y R2 (producción) |

---

## 10. Gotchas / notas importantes

- **Local y producción comparten el bucket R2** `ioqueartesanias`: pruebas locales que escriben media son visibles en producción.
- **Cloudflare cachea** `REAL`/`KEYCHAIN` hasta 4 h porque conservaron las mismas keys; el resto de imágenes usa keys nuevas.
- El **código Django va dentro de la imagen**: cambios de código requieren rebuild o `docker cp` + reinicio.
- Producción conserva registros stale de migraciones (`catalog_products.0002_alter_product_price`, `orders.0002_order_discount`); no estorban y **no deben borrarse**.
- `docker/nginx/default.conf` está montado como archivo individual; tras `git pull` hay que recrear nginx para aplicar la CSP.
- El frontend cachea la respuesta del API; tras cambios de datos, hacer **hard-refresh** (`Ctrl+Shift+R`).
- Fuentes locales de recursos: `/home/bayron/Documents/PROYECTOS/IOQUE/Recursos/` (videos, `img-standardized/` con 36 carpetas de razas).

---

## 11. Ideas / mejoras futuras (sin priorizar)

- Commitear y desplegar el cambio de orden `KEYCHAIN_REAL` (sección 5).
- Endurecimiento opcional para reducir ruido de bots en logs (los `Invalid HTTP_HOST` son escaneos rechazados correctamente; no urgentes).
- Cualquier nueva mejora de producto pendiente que se acuerde en la siguiente sesión.
