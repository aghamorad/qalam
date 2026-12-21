#!/bin/sh
# Clean, Trash-safe uninstaller for Qalam — Persian OCR & Converter.
# Moves all Qalam data, caches, legacy preference files, and optionally
# /Applications/Qalam.app into ~/.Trash (never permanently deletes with rm).
#
# Usage:
#   ./tools/uninstall.sh             # remove app data + legacy leftovers
#   ./tools/uninstall.sh --app-too   # also move Qalam.app to ~/.Trash
#   ./tools/uninstall.sh --dry-run   # preview only, change nothing

set -eu

DRY_RUN=0
INCLUDE_APP=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --app-too) INCLUDE_APP=1 ;;
    -h|--help)
      sed -n '2,9p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

TRASH="$HOME/.Trash"
STAMP="$(date +%Y%m%d-%H%M%S)"
FOUND=0

remove_item() {
  target="$1"
  if [ ! -e "$target" ] && [ ! -L "$target" ]; then
    return 0
  fi
  FOUND=$((FOUND + 1))
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] would move to Trash: $target"
    return 0
  fi
  mkdir -p "$TRASH"
  base="$(basename "$target")"
  dest="$TRASH/${base} (Qalam ${STAMP})"
  i=1
  while [ -e "$dest" ]; do
    i=$((i + 1))
    dest="$TRASH/${base} (Qalam ${STAMP}-${i})"
  done
  mv "$target" "$dest"
  echo "Moved to Trash: $target -> $dest"
}

remove_item "$HOME/Library/Application Support/Qalam"
remove_item "$HOME/Library/Caches/Qalam"
remove_item "$HOME/Library/Caches/ir.morad.qalam"
remove_item "$HOME/Library/Preferences/ir.morad.qalam.plist"
remove_item "$HOME/Library/Preferences/com.persian-ebook.persian-ebook.plist"
remove_item "$HOME/Library/Preferences/com.qalam.qalam.plist"
remove_item "$HOME/Library/Saved Application State/ir.morad.qalam.savedState"

if [ "$INCLUDE_APP" -eq 1 ]; then
  remove_item "/Applications/Qalam.app"
  remove_item "$HOME/Applications/Qalam.app"
fi

if [ "$FOUND" -eq 0 ]; then
  echo "Zero leftovers found — Qalam is already completely clean."
elif [ "$DRY_RUN" -eq 1 ]; then
  echo "Dry run complete: $FOUND item(s) would be moved to Trash."
else
  echo "Uninstall complete: $FOUND item(s) moved safely to ~/.Trash."
fi
