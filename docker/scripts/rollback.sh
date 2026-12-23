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

if [[ $# -lt 1 ]]; then
    echo "Usage: $0 <backup_stamp>" >&2
    exit 1
fi

STAMP="$1"
if [[ ! "${STAMP}" =~ ^[A-Za-z0-9_.-]+$ ]]; then
    echo "Invalid backup stamp" >&2
    exit 1
fi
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

DB_DUMP="${BACKUP_DIR}/${POSTGRES_DB}-${STAMP}.dump"
FILESTORE_TAR="${BACKUP_DIR}/${POSTGRES_DB}-${STAMP}-filestore.tar.gz"

if [[ ! -f "${DB_DUMP}" ]]; then
    echo "Backup dump not found: ${DB_DUMP}" >&2
    exit 1
fi
if [[ ! -f "${FILESTORE_TAR}" ]]; then
    echo "Filestore archive not found: ${FILESTORE_TAR}" >&2
    exit 1
fi

COMPOSE=(docker compose -f "${DOCKER_DIR}/docker-compose.prod.yml")
if [[ -f "${ENV_FILE}" ]]; then
    COMPOSE+=(--env-file "${ENV_FILE}")
fi

echo "[rollback] Stopping Odoo service..."
"${COMPOSE[@]}" stop odoo || true

echo "[rollback] Recreating database '${POSTGRES_DB}'..."
"${COMPOSE[@]}" exec -T db psql -U "${POSTGRES_USER}" -d postgres -c "DROP DATABASE IF EXISTS \"${POSTGRES_DB}\" WITH (FORCE);"
"${COMPOSE[@]}" exec -T db psql -U "${POSTGRES_USER}" -d postgres -c "CREATE DATABASE \"${POSTGRES_DB}\" OWNER \"${POSTGRES_USER}\";"

echo "[rollback] Restoring dump ${DB_DUMP}..."
"${COMPOSE[@]}" exec -T db pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --no-owner < "${DB_DUMP}"

echo "[rollback] Restoring filestore ${FILESTORE_TAR}..."
"${COMPOSE[@]}" run --rm --no-deps -T odoo bash -c "rm -rf /var/lib/odoo/filestore/${POSTGRES_DB} && mkdir -p /var/lib/odoo/filestore && tar -C /var/lib/odoo/filestore -xzf -" < "${FILESTORE_TAR}"

echo "[rollback] Starting Odoo service..."
"${COMPOSE[@]}" up -d odoo

echo "[rollback] Rollback to stamp=${STAMP} complete."
