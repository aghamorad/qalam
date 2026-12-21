"""Single self-contained storage root, structured logging, and Trash-safe cleanup.

Every file Qalam writes at runtime lives under one directory:

  macOS:   ~/Library/Application Support/Qalam/
             settings.json
             models/ketab-ocr/
             logs/qalam.log
             cache/

Nothing is written to ~/.cache/huggingface, and nothing is deleted with unlink
or rm: cleanups and uninstalls always move items safely into ~/.Trash.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import APP_NAME, BUNDLE_ID


def app_data_dir() -> Path:
    """Return Qalam's single runtime data directory (env-overridable for tests)."""
    override = os.environ.get("QALAM_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "qalam"


def models_dir() -> Path:
    return app_data_dir() / "models"


def ketab_model_dir() -> Path:
    return models_dir() / "ketab-ocr"


def logs_dir() -> Path:
    return app_data_dir() / "logs"


def log_file() -> Path:
    return logs_dir() / "qalam.log"


def cache_dir() -> Path:
    return app_data_dir() / "cache"


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file() or path.is_symlink():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def format_bytes(num_bytes: int) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


def legacy_paths() -> list[Path]:
    """Older preference/cache locations Qalam v0.1-v0.2 or macOS may create."""
    if sys.platform != "darwin":
        return []
    home = Path.home()
    return [
        home / "Library" / "Preferences" / "com.persian-ebook.persian-ebook.plist",
        home / "Library" / "Preferences" / f"{BUNDLE_ID}.plist",
        home / "Library" / "Preferences" / "com.qalam.qalam.plist",
        home / "Library" / "Caches" / APP_NAME,
        home / "Library" / "Caches" / BUNDLE_ID,
        home / "Library" / "Saved Application State" / f"{BUNDLE_ID}.savedState",
    ]


def uninstall_paths(include_app: bool = False) -> list[Path]:
    """Every path Qalam owns, for dry-run inspection and clean removal."""
    items = [app_data_dir(), *legacy_paths()]
    if include_app and sys.platform == "darwin":
        items.extend([
            Path("/Applications/Qalam.app"),
            Path.home() / "Applications" / "Qalam.app",
        ])
    return items


def move_to_trash(target: Path) -> Path | None:
    """Move a file or directory to ~/.Trash with a collision-safe name."""
    if not target.exists() and not target.is_symlink():
        return None
    trash = Path.home() / ".Trash"
    trash.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = trash / f"{target.name} (Qalam {stamp})"
    counter = 1
    while dest.exists():
        counter += 1
        dest = trash / f"{target.name} (Qalam {stamp}-{counter})"
    shutil.move(str(target), str(dest))
    return dest


def clear_model_cache() -> Path | None:
    """Move downloaded OCR models to ~/.Trash (never deletes permanently)."""
    return move_to_trash(ketab_model_dir())


def clear_app_data(include_legacy: bool = True, include_app: bool = False,
                   dry_run: bool = False) -> list[tuple[Path, Path | None]]:
    """Move Qalam's runtime data (and optionally legacy/app bundle) to Trash.

    Returns a list of ``(original_path, trashed_path_or_None)`` for every path
    that existed on disk.
    """
    candidates = [app_data_dir()]
    if include_legacy:
        candidates.extend(legacy_paths())
    if include_app and sys.platform == "darwin":
        candidates.extend([
            Path("/Applications/Qalam.app"),
            Path.home() / "Applications" / "Qalam.app",
        ])
    seen: set[Path] = set()
    moved: list[tuple[Path, Path | None]] = []
    for item in candidates:
        resolved = item
        if resolved in seen:
            continue
        seen.add(resolved)
        if not item.exists() and not item.is_symlink():
            continue
        if dry_run:
            moved.append((item, None))
        else:
            moved.append((item, move_to_trash(item)))
    return moved


def storage_report() -> dict[str, Any]:
    """Observable snapshot of everything Qalam stores on disk."""
    data = app_data_dir()
    m_dir = ketab_model_dir()
    l_dir = logs_dir()
    c_dir = cache_dir()
    s_file = settings_path()

    models_bytes = _dir_size(m_dir)
    logs_bytes = _dir_size(l_dir)
    cache_bytes = _dir_size(c_dir)
    settings_bytes = _dir_size(s_file)
    total_bytes = models_bytes + logs_bytes + cache_bytes + settings_bytes

    leftovers = [str(p) for p in legacy_paths() if p.exists() or p.is_symlink()]
    return {
        "data_dir": str(data),
        "data_dir_exists": data.exists(),
        "models_dir": str(m_dir),
        "models_bytes": models_bytes,
        "models_human": format_bytes(models_bytes),
        "logs_dir": str(l_dir),
        "log_file": str(log_file()),
        "logs_bytes": logs_bytes,
        "logs_human": format_bytes(logs_bytes),
        "cache_dir": str(c_dir),
        "cache_bytes": cache_bytes,
        "cache_human": format_bytes(cache_bytes),
        "settings_path": str(s_file),
        "settings_bytes": settings_bytes,
        "total_bytes": total_bytes,
        "total_human": format_bytes(total_bytes),
        "legacy_leftovers": leftovers,
    }


def get_logger(name: str = "qalam") -> logging.Logger:
    """Return a rotating file logger under ~/Library/Application Support/Qalam/logs/.

    Only logs operational events (engine, page counts, timings, error types);
    never writes document text to disk.
    """
    logger = logging.getLogger(name)
    target = log_file()
    # Rebind handler if QALAM_DATA_DIR changed during tests.
    current_paths = {
        Path(h.baseFilename)
        for h in logger.handlers
        if isinstance(h, RotatingFileHandler)
    }
    if target not in current_paths:
        for h in list(logger.handlers):
            if isinstance(h, RotatingFileHandler):
                h.close()
                logger.removeHandler(h)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                target,
                maxBytes=1_000_000,
                backupCount=3,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
            ))
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False
        except OSError:
            pass
    return logger


def tail_log(lines: int = 80) -> str:
    """Return the last ``lines`` lines of Qalam's log, or empty string."""
    target = log_file()
    if not target.is_file():
        return ""
    try:
        content = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-max(1, lines):])


class JsonSettings:
    """Minimal JSON preferences store inside Qalam's single data folder.

    Matches the subset of QSettings (value / setValue / sync) the GUI uses so
    there are zero scattered plist files in ~/Library/Preferences.
    """

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else settings_path()
        self._data: dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        if not self.path.is_file():
            self._data = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self._data = raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            self._data = {}

    def value(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (QSettings API)
        self._data[key] = value
        self.sync()

    def sync(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tmp.replace(self.path)
        except OSError:
            pass
