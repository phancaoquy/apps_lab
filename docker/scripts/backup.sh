#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOCKER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${DOCKER_DIR}/.env"

if [[ -f "${ENV_FILE}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${ENV_FILE}"
    set +a
fi

POSTGRES_DB="${POSTGRES_DB:-odoo_prod}"
POSTGRES_USER="${POSTGRES_USER:-odoo}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/apps_lab}"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
STAMP="${1:-$(date -u +%Y%m%dT%H%M%SZ)}"

COMPOSE=(docker compose -f "${DOCKER_DIR}/docker-compose.prod.yml")
if [[ -f "${ENV_FILE}" ]]; then
    COMPOSE+=(--env-file "${ENV_FILE}")
fi

mkdir -p "${BACKUP_DIR}"
DB_DUMP="${BACKUP_DIR}/${POSTGRES_DB}-${STAMP}.dump"
FILESTORE_TAR="${BACKUP_DIR}/${POSTGRES_DB}-${STAMP}-filestore.tar.gz"

echo "[backup] Dumping database '${POSTGRES_DB}' to ${DB_DUMP}..."
"${COMPOSE[@]}" exec -T db pg_dump -U "${POSTGRES_USER}" -Fc "${POSTGRES_DB}" > "${DB_DUMP}"

echo "[backup] Archiving filestore for '${POSTGRES_DB}' to ${FILESTORE_TAR}..."
if "${COMPOSE[@]}" exec -T odoo test -d "/var/lib/odoo/filestore/${POSTGRES_DB}"; then
    "${COMPOSE[@]}" exec -T odoo tar -C /var/lib/odoo/filestore -czf - "${POSTGRES_DB}" > "${FILESTORE_TAR}"
else
    tar -czf "${FILESTORE_TAR}" --files-from /dev/null
    echo "[backup] Note: filestore directory not present yet; wrote empty archive."
fi

echo "[backup] Pruning backups older than ${BACKUP_RETENTION_DAYS} days in ${BACKUP_DIR}..."
find "${BACKUP_DIR}" -type f \( -name "*.dump" -o -name "*-filestore.tar.gz" \) -mtime +"${BACKUP_RETENTION_DAYS}" -delete

echo "[backup] Completed stamp=${STAMP}"
echo "${STAMP}"
