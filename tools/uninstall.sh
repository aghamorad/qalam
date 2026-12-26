#!/bin/sh
# Preview: ./tools/uninstall.sh --dry-run. Add --app-too only to include
# a positively identified Qalam bundle. Never remove unrelated contents.
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)"
if [ -x "$ROOT/.venv/bin/python" ]; then
  PY="$ROOT/.venv/bin/python"
else
  PY=python3
fi
cd "$ROOT"
# Use exactly the same ownership checks, targets and no-overwrite Trash logic
# as the app and CLI. Only Python's standard library is needed.
exec "$PY" - "$@" <<'PY'
import argparse, sys
from persian_ebook.paths import clear_app_data
p = argparse.ArgumentParser(description="Move verified Qalam storage to Trash.")
p.add_argument("--dry-run", action="store_true")
p.add_argument("--app-too", action="store_true")
a=p.parse_args()
try:
    entries=clear_app_data(include_app=a.app_too, dry_run=a.dry_run)
except (ValueError, OSError) as exc:
    sys.exit(f"Cleanup stopped: {exc}")
for origin,dest in entries:
    print(f"Would move to Trash: {origin}" if a.dry_run else f"Moved: {origin} -> {dest}")
print(f"{len(entries)} recognized entries. Unrecognized contents are not removed.")
PY
