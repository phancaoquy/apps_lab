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
    echo "Usage: $0 <comma_separated_modules>" >&2
    exit 1
fi

MODULES="$1"
if [[ ! "${MODULES}" =~ ^[A-Za-z0-9_]+(,[A-Za-z0-9_]+)*$ ]]; then
    echo "Invalid module list" >&2
    exit 1
fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOCKER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${DOCKER_DIR}/.env"
TEMPLATE_FILE="${DOCKER_DIR}/odoo.prod.conf.template"
RENDERED_CONF="${DOCKER_DIR}/odoo.prod.conf"

if [[ ! -f "${ENV_FILE}" ]]; then
    echo "Missing ${ENV_FILE}. Copy docker/.env.example to docker/.env and set real secrets." >&2
    exit 1
fi

load_env_file "${ENV_FILE}"

: "${POSTGRES_DB:?POSTGRES_DB must be set in .env}"
: "${POSTGRES_USER:?POSTGRES_USER must be set in .env}"
: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set in .env}"
: "${ODOO_ADMIN_PASSWD:?ODOO_ADMIN_PASSWD must be set in .env}"
: "${ODOO_DBFILTER:?ODOO_DBFILTER must be set in .env}"
ODOO_WORKERS="${ODOO_WORKERS:-2}"
ODOO_CRON_THREADS="${ODOO_CRON_THREADS:-1}"
export POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD ODOO_ADMIN_PASSWD ODOO_DBFILTER ODOO_WORKERS ODOO_CRON_THREADS

if command -v envsubst >/dev/null 2>&1; then
    envsubst < "${TEMPLATE_FILE}" > "${RENDERED_CONF}"
else
    python3 -c '
import os, re, sys
tmpl = open(sys.argv[1], encoding="utf-8").read()
rendered = re.sub(r"\$\{([A-Z0-9_]+)\}", lambda m: os.environ[m.group(1)], tmpl)
open(sys.argv[2], "w", encoding="utf-8").write(rendered)
' "${TEMPLATE_FILE}" "${RENDERED_CONF}"
fi
if [[ "$(id -u)" -eq 0 ]]; then
    chown 101:101 "${RENDERED_CONF}" && chmod 600 "${RENDERED_CONF}"
else
    chmod 644 "${RENDERED_CONF}"
fi

COMPOSE=(docker compose -f "${DOCKER_DIR}/docker-compose.prod.yml" --env-file "${ENV_FILE}")
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

echo "[upgrade] Ensuring database service is running..."
"${COMPOSE[@]}" up -d --wait db

echo "[upgrade] Running pre-upgrade backup (stamp=${STAMP})..."
bash "${SCRIPT_DIR}/backup.sh" "${STAMP}" >/dev/null

echo "[upgrade] Building production Odoo image..."
"${COMPOSE[@]}" build odoo

echo "[upgrade] Stopping Odoo service for atomic upgrade (-u ${MODULES})..."
"${COMPOSE[@]}" stop odoo || true

if ! "${COMPOSE[@]}" run --rm odoo odoo -c /etc/odoo/odoo.conf -d "${POSTGRES_DB}" -u "${MODULES}" --stop-after-init --log-level=warn; then
    echo "[upgrade] ERROR: Module upgrade failed!" >&2
    echo "[upgrade] Rollback command: bash ${SCRIPT_DIR}/rollback.sh ${STAMP}" >&2
    exit 1
fi

echo "[upgrade] Starting Odoo service..."
"${COMPOSE[@]}" up -d odoo

echo "[upgrade] Waiting up to 60s for /web/health..."
for _ in $(seq 1 30); do
    if "${COMPOSE[@]}" exec -T odoo python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8069/web/health', timeout=3)" >/dev/null 2>&1; then
        echo "[upgrade] Healthy! Deployed modules=${MODULES} (backup stamp=${STAMP})."
        exit 0
    fi
    sleep 2
done

echo "[upgrade] ERROR: Odoo failed /web/health check within 60s!" >&2
echo "[upgrade] Rollback command: bash ${SCRIPT_DIR}/rollback.sh ${STAMP}" >&2
exit 1
