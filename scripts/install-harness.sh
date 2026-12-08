#!/usr/bin/env bash
set -euo pipefail

HARNESS_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACTION="install"
TARGET=""
MODE="merge"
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
    --dry-run|--json)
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
  echo "Usage: $0 <target_dir> [--update] [--mode merge|force] [--dry-run] [--json]" >&2
  exit 1
fi

exec uv run --project "$HARNESS_ROOT" odoo-harness "$ACTION" "$TARGET" --mode "$MODE" "${EXTRA_ARGS[@]}"
