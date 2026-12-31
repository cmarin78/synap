#!/usr/bin/env bash
set -euo pipefail

# Verify every Helios source file in hl/. Pass --build to also compile
# top-level binaries into target/.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD=0

if [[ "${1:-}" == "--build" ]]; then
  BUILD=1
fi

mapfile -t HL_FILES < <(find "$ROOT/hl" -type f -name '*.hl' | sort)
if [[ ${#HL_FILES[@]} -eq 0 ]]; then
  echo "check_helios: no .hl files found under $ROOT/hl" >&2
  exit 1
fi

for f in "${HL_FILES[@]}"; do
  helios check "$f"
done

if [[ "$BUILD" -eq 1 ]]; then
  mkdir -p "$ROOT/target"
  for f in "${HL_FILES[@]}"; do
    if grep -qE '^fn main\(' "$f"; then
      rel="${f#$ROOT/hl/}"
      name="$(basename "$f" .hl)"
      # Entry points named main.hl map to their package binary name.
      if [[ "$rel" == "gateway/main.hl" ]]; then
        name="gateway"
      elif [[ "$rel" == "cli/main.hl" ]]; then
        name="cli"
      elif [[ "$rel" == "mcp/main.hl" ]]; then
        name="mcp"
      fi
      echo "building target/synap-${name} from ${f#$ROOT/}"
      helios build "$f" -o "$ROOT/target/synap-${name}"
    fi
  done
fi
