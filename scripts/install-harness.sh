#!/usr/bin/env bash
set -euo pipefail

HARNESS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACTION="install"
TARGET=""
MODE="merge"
BOOTSTRAP=0
DRY_RUN=0
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --update)
      ACTION="update"
      shift
      ;;
    --mode)
      MODE="$2"
      shift 2
      ;;
    --bootstrap)
      BOOTSTRAP=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      EXTRA_ARGS+=("$1")
      shift
      ;;
    --json)
      EXTRA_ARGS+=("$1")
      shift
      ;;
    -*)
      echo "Unknown flag: $1" >&2
      exit 1
      ;;
    *)
      TARGET="$1"
      shift
      ;;
  esac
done

if [[ -z "$TARGET" ]]; then
  echo "Usage: $0 <target_dir> [--update] [--mode merge|force] [--dry-run] [--json] [--bootstrap]" >&2
  exit 1
fi

uv run --project "$HARNESS_ROOT" odoo-harness "$ACTION" "$TARGET" --mode "$MODE" "${EXTRA_ARGS[@]}"

if [[ "$BOOTSTRAP" -eq 1 && "$DRY_RUN" -eq 0 ]]; then
  (
    cd "$TARGET"
    uv sync
    if [[ -f package-lock.json ]]; then
      npm ci
    elif [[ -f package.json ]]; then
      npm install
    fi
    uv run odoo-harness doctor
  )
fi
