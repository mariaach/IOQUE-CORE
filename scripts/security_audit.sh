#!/usr/bin/env bash
# Auditoría de seguridad local: dependencias, configuración Django y pruebas.
# Uso: ./scripts/security_audit.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"

echo "==> Dependencias vulnerables (pip-audit)"
if "${PYTHON}" -m pip_audit --version >/dev/null 2>&1; then
  "${PYTHON}" -m pip_audit -r "${ROOT_DIR}/backend/requirements/prod.txt"
else
  echo "pip-audit no está instalado. Instálalo con: ${PYTHON} -m pip install pip-audit"
fi

echo
echo "==> Configuración Django (check --deploy)"
(
  cd "${ROOT_DIR}/backend"
  DJANGO_DEBUG=False "${PYTHON}" manage.py check --deploy
)

echo
echo "==> Pruebas de seguridad y flujo de pagos"
(
  cd "${ROOT_DIR}/backend"
  "${PYTHON}" manage.py test \
    apps.orders \
    apps.analytics \
    apps.catalog.products.tests_security \
    --verbosity 1
)

echo
echo "Auditoría completada."
