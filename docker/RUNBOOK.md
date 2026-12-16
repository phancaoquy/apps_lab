# Production Deployment Runbook (`docker/`)

## 1. Initial Linux Docker Host Setup

1. Clone `apps_lab` on the deploy server (e.g. `/opt/apps_lab`) and install Docker + Docker Compose v2.
2. Copy `docker/.env.example` to `docker/.env` (never commit `.env` or `docker/odoo.prod.conf`):
   ```bash
   cp docker/.env.example docker/.env
   ```
3. Pin `ODOO_BASE_IMAGE` in `docker/.env` to a verified digest matching the detected `01_base` version (e.g. `19.0`):
   ```bash
   docker pull odoo:<odoo_version>
   docker inspect --format='{{index .RepoDigests 0}}' odoo:<odoo_version>
   ```
4. Generate a strong `POSTGRES_PASSWORD` and PBKDF2-SHA512 `ODOO_ADMIN_PASSWD`.
5. Configure your reverse proxy (Caddy/Nginx/Traefik) to terminate TLS and forward traffic to `127.0.0.1:8069` with `X-Forwarded-Proto` / `X-Forwarded-Host` (`proxy_mode = True` is enabled in `odoo.prod.conf.template`).

## 2. Python `external_dependencies`

Every PyPI package listed under `"external_dependencies": {"python": [...]}` in any addon's `__manifest__.py` MUST be pinned in `docker/requirements.txt` (enforced deterministically by `ODOO19-DEP-003`). `docker/Dockerfile` installs `docker/requirements.txt` into both `prod` and `test` images.

## 3. Automated Backup, Atomic Upgrade (`-u`), and Rollback

- **Backup**: `bash docker/scripts/backup.sh` dumps PostgreSQL (`pg_dump -Fc`) and archives `/var/lib/odoo/filestore/<db>` into `$BACKUP_DIR`, pruning backups older than `$BACKUP_RETENTION_DAYS`.
- **Upgrade**: `bash docker/scripts/upgrade.sh mod_a,mod_b` renders `docker/odoo.prod.conf`, takes a pre-upgrade backup, builds the `prod` image, runs `odoo -u mod_a,mod_b --stop-after-init`, restarts `odoo`, and verifies `http://127.0.0.1:8069/web/health` within 60s.
- **Rollback**: If an upgrade fails, run the printed stamp command:
  ```bash
  bash docker/scripts/rollback.sh <STAMP>
  ```

## 4. GitHub Actions CD Secrets

Configure the `production` GitHub Environment (recommended: required reviewers enabled) with:
- `DEPLOY_HOST`
- `DEPLOY_USER`
- `DEPLOY_SSH_KEY`
- `DEPLOY_PATH` (path to the repo checkout on the server)
- `DEPLOY_PORT` (optional, defaults to `22`)
