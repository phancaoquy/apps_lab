#!/usr/bin/env bash
# render.sh — Lint and render a PlantUML swimlane .puml file to .svg (and optional .png)
# via public plantuml.com server. Do NOT pass confidential workflows without a local JVM jar.
set -euo pipefail

SRC="${1:?Usage: render.sh <file.puml> [--png]}"
WANT_PNG="${2:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENCODER="$SCRIPT_DIR/plantuml_encode.py"

[ -f "$SRC" ] || { echo "ERROR: File not found: $SRC"; exit 1; }
[ -f "$ENCODER" ] || { echo "ERROR: Missing encoder: $ENCODER"; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 is required to encode PlantUML source."; exit 1; }

SVG="${SRC%.puml}.svg"
LINTER="$SCRIPT_DIR/puml-activity-lint.mjs"
if [ -z "${LINT_SKIP:-}" ] && [ -f "$LINTER" ]; then
  if command -v node >/dev/null 2>&1; then
    if ! node "$LINTER" "$SRC"; then
      echo "ERROR: Structural lint failed; fix errors above before rendering."
      exit 1
    fi
  else
    echo "WARN: node not found — skipping structural pre-check."
  fi
fi

ENCODED="$(python3 "$ENCODER" "$SRC")" || { echo "ERROR: Failed to encode $SRC"; exit 1; }
URL="https://www.plantuml.com/plantuml/svg/${ENCODED}"
HTTP_CODE="$(curl -s -o "$SVG" -w "%{http_code}" --max-time 20 "$URL" || echo "000")"

if [ "$HTTP_CODE" != "200" ]; then
  rm -f "$SVG"
  echo "ERROR: PlantUML render failed (HTTP $HTTP_CODE)."
  exit 1
fi

SIZE="$(wc -c < "$SVG" | tr -d ' ')"
if [ "$SIZE" -lt 200 ] || grep -q "Syntax Error\|An error has occured\|cannot find message" "$SVG" 2>/dev/null; then
  echo "ERROR: PlantUML returned syntax error SVG (${SIZE} bytes) at $SVG."
  exit 1
fi

echo "OK: Rendered $SVG via plantuml.com"

if [ "$WANT_PNG" = "--png" ]; then
  PNG="${SRC%.puml}.png"
  PNG_URL="https://www.plantuml.com/plantuml/png/${ENCODED}"
  PNG_CODE="$(curl -s -o "$PNG" -w "%{http_code}" --max-time 20 "$PNG_URL" || echo "000")"
  if [ "$PNG_CODE" = "200" ] && [ "$(wc -c < "$PNG" | tr -d ' ')" -gt 500 ]; then
    echo "OK: Rendered $PNG"
  else
    rm -f "$PNG"
    echo "WARN: PNG render failed (HTTP $PNG_CODE); SVG remains intact."
  fi
fi
