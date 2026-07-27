#!/usr/bin/env bash
# Export every docs/diagrams/*.mmd to .svg. Both are committed, per the style guide.
#
# Committed so the SVGs are REGENERABLE rather than hand-exported one-offs: if a
# diagram changes, the export is one command, and a reviewer can check the .svg
# actually matches its .mmd source.
#
# Uses MMDC_BIN when provided. Otherwise npx runs the pinned mermaid-cli release:
#   ./scripts/export_diagrams.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIAGRAMS="$ROOT/docs/diagrams"
CONFIG="$(mktemp -t mermaid-config-XXXXXX.json)"
trap 'rm -f "$CONFIG"' EXIT

# Neutral theme and a generous width: these diagrams carry MEASURED numbers in their
# node labels, and a default-width render truncates them.
cat > "$CONFIG" <<'JSON'
{ "theme": "neutral", "themeVariables": { "fontSize": "14px" } }
JSON

if [[ -n "${MMDC_BIN:-}" ]]; then
  read -r -a MMDC_CMD <<< "$MMDC_BIN"
else
  MMDC_CMD=(npx --yes @mermaid-js/mermaid-cli@11.16.0)
fi

if ! command -v "${MMDC_CMD[0]}" >/dev/null 2>&1; then
  echo "FAIL: mermaid-cli command not found." >&2
  echo "      The .mmd sources are the authoritative form and render natively on GitHub." >&2
  exit 1
fi

count=0
for src in "$DIAGRAMS"/*.mmd; do
  out="${src%.mmd}.svg"
  printf '  %-34s -> %s\n' "$(basename "$src")" "$(basename "$out")"
  "${MMDC_CMD[@]}" \
    --input "$src" --output "$out" --configFile "$CONFIG" --backgroundColor white \
    >/dev/null 2>&1 || { echo "FAIL: could not render $(basename "$src")" >&2; exit 1; }
  count=$((count + 1))
done

echo
echo "exported $count diagram(s) to docs/diagrams/"
