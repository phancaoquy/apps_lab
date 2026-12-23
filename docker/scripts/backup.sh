#!/usr/bin/env bash
set -euo pipefail

load_env_file() {
    local line key value
    while IFS= read -r line || [[ -n "${line}" ]]; do
        line="${line%$'\r'}"
        [[ "${line}" =~ ^[[:space:]]*$ || "${line}" =~ ^[[:space:]]*# ]] && continue
        if [[ "${line}" != *=* ]]; then
            echo "Invalid .env assignment" >&2
            return 1
        fi
        key="${line%%=*}"
        value="${line#*=}"
        if [[ ! "${key}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
            echo "Invalid .env key" >&2
            return 1
        fi
        if [[ ${#value} -ge 2 ]] &&
            [[ ( "${value:0:1}" == '"' && "${value: -1}" == '"' ) ||
               ( "${value:0:1}" == "'" && "${value: -1}" == "'" ) ]]; then
            value="${value:1:${#value}-2}"
        fi
        export "${key}=${value}"
    done < "$1"
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOCKER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${DOCKER_DIR}/.env"

if [[ -f "${ENV_FILE}" ]]; then
    load_env_file "${ENV_FILE}"
fi

POSTGRES_DB="${POSTGRES_DB:-odoo_prod}"
if [[ ! "${POSTGRES_DB}" =~ ^[A-Za-z0-9_]+$ ]]; then
    echo "Invalid database name" >&2
    exit 1
fi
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
