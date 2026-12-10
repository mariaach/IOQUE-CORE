# Revisión y endurecimiento de seguridad

Fecha: 2026-12-10  
Rama: `security/hardening` (creada desde `master`)

## 1. Alcance y método

Se revisó el backend Django (`backend/`), la configuración de despliegue
(`docker-compose.yml`, `docker/Dockerfile`, `docker/nginx/default.conf`), las
dependencias (`backend/requirements/`) y el JavaScript servido al navegador
(`static/js/app.js`, `static/whatsapp-widget/widget.js`).

El análisis combinó revisión manual de código, búsqueda de patrones peligrosos
(inyección SQL, SSRF, XSS, secretos embebidos, deserialización, ejecución de
comandos), revisión de controles existentes y verificación de sintaxis. No se
ejecutó un pentest dinámico ni un escaneo de infraestructura.

## 2. Resumen de hallazgos y remediaciones

| # | Hallazgo | Severidad | CWE / OWASP | Remediación aplicada |
|---|----------|-----------|-------------|----------------------|
| 1 | XSS almacenado en el catálogo, carrito y widget de WhatsApp: nombres, categorías, URLs y textos del admin se insertaban con `innerHTML` sin escapar; los `onclick` se construían concatenando datos del producto. | Alta | CWE-79 / A03:2021 | Se añadió `escapeHtml`/`escapeAttr`, se validan URLs (`safeUrl`) y los manejadores usan IDs/índices numéricos en lugar de datos. Se subió la versión de caché de `app.js`. |
| 2 | Fuga de detalles internos del proveedor de pagos: el texto de la excepción de Nequi se devolvía al cliente y se guardaba en `failure_reason`, campo expuesto por la API. | Media | CWE-209, CWE-200 / A04:2021 | Mensaje genérico al cliente, detalle solo en logs del servidor, `failure_reason` saneado y eliminado del serializer público. |
| 3 | Valores por defecto inseguros para producción: `SECRET_KEY` y `POSTGRES_PASSWORD` tenían valores conocidos y no se validaba la longitud de la clave. | Alta | CWE-798, CWE-1188 / A05:2021 | La aplicación falla al arrancar en producción si la clave es débil/corta o la contraseña de BD es la de ejemplo. `.env.example` actualizado. |
| 4 | El token del webhook de Nequi podía viajar en `?token=` y quedar registrado en los logs de acceso de nginx. | Media | CWE-598, CWE-532 / A09:2021 | Formato de log sin query string (`$uri` en vez de `$request`). Se mantiene HMAC como método recomendado. |
| 5 | Cabeceras de seguridad no se aplicaban a estáticos/media por la herencia de `add_header` en nginx; faltaba HSTS en respuestas servidas directamente por nginx y la CSP era mejorable. | Media | CWE-693 / A05:2021 | Se eliminaron los `add_header` locales que rompían la herencia, se añadió HSTS, `X-Permitted-Cross-Domain-Policies` y directivas CSP (`object-src`, `base-uri`, `form-action`). |
| 6 | Falta de límites de entrada en la creación de pedidos: número de artículos y cantidad por artículo sin tope. | Media | CWE-770, CWE-400 / A04:2021 | Máximo 50 artículos y 100 unidades por artículo, validados en el serializer. |
| 7 | Se podía solicitar un nuevo pago para un pedido ya pagado, completado, reembolsado o cancelado. | Media | CWE-841 / A04:2021 | `OrderService.create_payment` rechaza esos estados y totales no positivos. |
| 8 | Dependencias con mínimos que permitían versiones con CVEs conocidas (`requests` 2.31, `Pillow` 11.1). | Alta | CWE-1104 / A06:2021 | Mínimos elevados a versiones parcheadas (`requests>=2.32.4`, `Pillow>=11.3.0`, `Django>=5.2.6`, `psycopg2-binary>=2.9.10`, `django-storages>=1.14.4`). |
| 9 | Contenedores sin `no-new-privileges` y límite de subida de nginx (50 MB) mayor que el de Django (10 MB). | Baja | CWE-250, CWE-400 / A05:2021 | `security_opt: no-new-privileges:true` en postgres/django/nginx y `client_max_body_size 10M`. |
| 10 | El superusuario automático solo bloqueaba una lista corta de contraseñas. | Media | CWE-521 / A07:2021 | Se aplica `validate_password` con los validadores de Django antes de crear el usuario. |
| 11 | El webhook de pagos no tenía un límite de frecuencia específico. | Baja | CWE-770 / A04:2021 | `ScopedRateThrottle` con cuota `payments` (30/min por defecto, configurable). |

## 3. Controles que ya estaban bien implementados

- **SSRF y lectura de archivos**: el admin de imágenes valida esquema, puerto,
  credenciales, resuelve DNS y rechaza rangos no globales; valida rutas dentro
  de `/Recursos` y detecta el formato real de la imagen con Pillow.
- **Acceso a pedidos**: token firmado con `SECRET_KEY`, caducidad configurable y
  comparación del número de pedido; no se confía en el número correlativo.
- **Webhook Nequi**: firma HMAC-SHA256 en tiempo constante; si no hay secreto
  configurado responde 503 en lugar de quedar abierto.
- **SQL**: todo el acceso a datos usa el ORM; no se encontraron consultas
  crudas ni interpolación de SQL.
- **Secretos en git**: `.env` está ignorado y no se encontraron claves de API,
  tokens de Stripe/Nequi ni claves privadas en archivos versionados.
- **Analítica**: cookie opaca, solo se guarda su HMAC, se ignora `CF-IPCountry`
  si el salto no viene de un proxy de confianza y no se persiste la IP.
- **Contenedores**: la aplicación corre como usuario `django` mediante `gosu`;
  PostgreSQL solo se publica en `127.0.0.1`; nginx apaga `server_tokens`.

## 4. Mapeo con estándares y normativas

> Este mapeo indica alineación técnica; la certificación o declaración de
> cumplimiento requiere evidencias organizativas, auditoría y gestión continua.

| Estándar / norma | Controles cubiertos |
|------------------|---------------------|
| **OWASP Top 10 2021** | A03 (XSS), A04 (diseño inseguro: límites y estados de pago), A05 (configuración), A06 (componentes vulnerables), A07 (autenticación), A09 (logging). |
| **OWASP ASVS 4.0.3** | V1 (arquitectura), V2 (autenticación), V3 (sesión), V4 (control de acceso), V5 (validación de entrada), V7 (errores y logs), V8 (protección de datos), V9 (comunicaciones), V12 (archivos), V14 (configuración). |
| **CWE Top 25** | CWE-79, CWE-200, CWE-209, CWE-250, CWE-400, CWE-598, CWE-770, CWE-798, CWE-1104, CWE-1188. |
| **ISO/IEC 27001:2022 (Anexo A)** | A.8.8 (vulnerabilidades técnicas), A.8.9 (configuración), A.8.12 (DLP), A.8.16 (monitorización), A.8.20 (redes), A.8.23 (filtrado web), A.8.24 (criptografía), A.8.26 (requisitos de seguridad de aplicaciones), A.8.28 (codificación segura). |
| **NIST SSDF (SP 800-218)** | PO.3, PS.1, PS.2, PS.3, PW.4, PW.5, PW.7, PW.9, RV.1. |
| **PCI DSS v4.0 (alcance reducido)** | No se almacenan datos de tarjeta; el pago se delega en Nequi. Se refuerzan 6.2 (desarrollo seguro), 6.3 (vulnerabilidades), 8.3 (autenticación), 10 (logs) y 11.3 (pruebas). |
| **GDPR / Ley 1581 de Colombia** | Minimización (analítica anónima), seguridad del tratamiento (criptografía en tránsito, control de acceso), y base para documentar retención y derechos de titulares. |

## 5. Verificación

```bash
# Sintaxis Python
python3 -m py_compile backend/config/settings.py \
  backend/apps/orders/{serializers,services,views,tests}.py \
  backend/apps/payments/{views,providers}.py \
  backend/scripts/create_superuser.py

# Configuración de Django para producción
cd backend && python manage.py check --deploy

# Pruebas de pagos, pedidos y seguridad de imágenes
cd backend && python manage.py test apps.orders apps.analytics apps.catalog.products.tests_security

# Dependencias (requiere pip-audit)
./scripts/security_audit.sh
```

## 6. Riesgos residuales y recomendaciones

1. **CSP con `'unsafe-inline'`**: el HTML usa atributos `onclick`; retirarlo
   exige migrar los manejadores a `addEventListener`. Mientras tanto, el escape
   de datos mitiga el XSS.
2. **Webhook con token en URL**: se conserva por compatibilidad con Nequi. Se
   recomienda usar solo la firma HMAC y rotar `NEQUI_WEBHOOK_SECRET` si alguna
   URL con token pudo quedar en logs históricos.
3. **SSRF con DNS rebinding**: la validación resuelve el host antes de la
   petición; un atacante con acceso al admin podría intentar un rebinding. El
   riesgo es bajo (requiere admin) y se recomienda restringir el acceso al admin
   por IP/VPN.
4. **Idempotencia como portador**: una clave de idempotencia válida permite
   recuperar el pedido asociado. El frontend ahora usa `crypto.randomUUID()`
   cuando está disponible; a futuro conviene ligar la recuperación a un token
   firmado.
5. **Administración**: habilitar MFA para el admin (p. ej. `django-otp`),
   restringir `/admin/` por IP y revisar periódicamente los usuarios.
6. **Operación**: usar un gestor de secretos, rotar credenciales, cifrar y
   probar backups, centralizar logs (SIEM) con alertas para eventos de pago y
   ejecutar `pip-audit`/escaneo de imágenes en CI.
7. **TLS**: nginx escucha HTTP y se asume terminación en Cloudflare. Verificar
   que el origen no sea accesible directamente desde Internet.
8. **Archivos legado**: `backend/app.js` e `backend/index.html` no son servidos
   por Django (se usa `templates/index.html` + `static/js/app.js`), pero
   conservan el código antiguo. Se recomienda eliminarlos en una tarea aparte.
