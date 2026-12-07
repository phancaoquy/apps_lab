#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
    echo "Usage: $0 <backup_stamp>" >&2
    exit 1
fi

STAMP="$1"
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
