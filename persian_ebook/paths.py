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
import plistlib
import tempfile
import sys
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
    """Regular-file byte totals. A symlink does not own its target's bytes."""
    if path.is_symlink() or not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
        for name in files:
            try:
                item = Path(root) / name
                if not item.is_symlink() and item.is_file():
                    total += item.stat().st_size
            except OSError:
                pass
    return total


def assert_owned_path(item: Path, root: Path | None = None) -> None:
    """Do not follow aliases for application storage and cleanup."""
    root = app_data_dir() if root is None else root
    if not root.is_absolute() or ".." in root.parts or not item.is_relative_to(root):
        raise ValueError("Invalid Qalam storage location.")
    # macOS has three root-owned conventional /private aliases. Reject other
    # symbolic ancestors, including a symlink ABOVE an overridden data root.
    darwin_alias = {"/tmp": "/private/tmp", "/var": "/private/var", "/etc": "/private/etc"}
    for node in (item, *item.parents):
        if node.is_symlink() and not (sys.platform == "darwin" and
                darwin_alias.get(str(node)) == str(node.resolve())):
            raise ValueError("Qalam storage points through a symbolic link; nothing changed.")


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


SYSTEM_APPLICATIONS = Path("/Applications")


def _installed_apps() -> list[Path]:
    if sys.platform != "darwin":
        return []
    found = []
    for base in (SYSTEM_APPLICATIONS, Path.home() / "Applications"):
        bundle = base / "Qalam.app"
        info = bundle / "Contents" / "Info.plist"
        try:
            assert_owned_path(info, base)
            if info.is_file() and info.stat().st_size <= 1024 * 1024:
                with info.open("rb") as fp:
                    pl = plistlib.load(fp)
                if (pl.get("CFBundleIdentifier") == BUNDLE_ID and
                        pl.get("CFBundleExecutable") == "Qalam"):
                    found.append(bundle)
        except (OSError, ValueError, plistlib.InvalidFileException, AttributeError):
            continue
    return found


def _check_data_cleanup() -> None:
    data = app_data_dir()
    assert_owned_path(data)
    if (data.name.lower() not in ("qalam", "qalam-data") or data == Path.home() or
            data in Path.home().parents or data.parent == Path(data.anchor)):
        raise ValueError("Not a dedicated Qalam data directory; refusing cleanup.")


def uninstall_paths(include_app: bool = False) -> list[Path]:
    """Only known Qalam runtime entries, never the entire chosen container."""
    _check_data_cleanup()
    items = [settings_path(), logs_dir(), cache_dir(), ketab_model_dir(), *legacy_paths()]
    return items + (_installed_apps() if include_app else [])


def move_to_trash(target: Path) -> Path | None:
    if not os.path.lexists(target):
        return None
    home = Path.home()
    trash = home / ".Trash"
    assert_owned_path(trash, home)
    trash.mkdir(mode=0o700, exist_ok=True)
    # Private unique container; never replace an earlier backup or fall back
    # to recursive copy-and-delete across volumes.
    slot = Path(tempfile.mkdtemp(prefix="Qalam - ", dir=trash))
    dest = slot / target.name
    receipt = slot / "Restore location.json"
    try:
        receipt.write_text(json.dumps({"original": str(target), "item": target.name},
                                      ensure_ascii=False) + "\n", encoding="utf-8")
        target.rename(dest)
    except OSError:
        receipt.unlink(missing_ok=True)
        slot.rmdir()
        raise
    return dest


def clear_model_cache() -> Path | None:
    _check_data_cleanup()
    assert_owned_path(ketab_model_dir())
    return move_to_trash(ketab_model_dir())


def clear_app_data(include_legacy: bool = True, include_app: bool = False,
                   dry_run: bool = False) -> list[tuple[Path, Path | None]]:
    """Preview or trash managed entries only. Unrecognized neighbors stay put."""
    _check_data_cleanup()
    data = app_data_dir()
    entries = [settings_path(), logs_dir(), cache_dir(), ketab_model_dir()]
    if include_legacy:
        entries.extend(legacy_paths())
    if include_app:
        entries.extend(_installed_apps())
    reviewed = []
    for item in dict.fromkeys(entries):
        if item.is_relative_to(data):
            assert_owned_path(item, data)
        elif item.is_relative_to(Path.home()):
            assert_owned_path(item, Path.home())
        if os.path.lexists(item):
            reviewed.append(item)
    result = [(item, None if dry_run else move_to_trash(item)) for item in reviewed]
    if not dry_run:
        # rmdir cannot consume a neighbor, even if it appeared after preview.
        for empty in (models_dir(), data):
            try:
                empty.rmdir()
            except OSError:
                pass
    return result


def storage_report() -> dict[str, Any]:
    """Observable snapshot of everything Qalam stores on disk."""
    data = app_data_dir()
    m_dir = ketab_model_dir()
    l_dir = logs_dir()
    c_dir = cache_dir()
    s_file = settings_path()

    for target in (m_dir, l_dir, c_dir, s_file):
        assert_owned_path(target, data)
    models_bytes = _dir_size(m_dir)
    logs_bytes = _dir_size(l_dir)
    cache_bytes = _dir_size(c_dir)
    settings_bytes = _dir_size(s_file)
    total_bytes = _dir_size(data)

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
    try:
        assert_owned_path(target)
    except ValueError:
        # Never retain an old file handler when later configuration is unsafe.
        for h in list(logger.handlers):
            if isinstance(h, RotatingFileHandler):
                h.close()
                logger.removeHandler(h)
        logger.propagate = False
        return logger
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
    try:
        assert_owned_path(target)
        if not target.is_file():
            return ""
        content = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError,ValueError):
        return ""
    return "\n".join(content[-max(1, lines):])


class JsonSettings:
    """Minimal JSON preferences store inside Qalam's single data folder.

    Matches the subset of QSettings (value / setValue / sync) the GUI uses so
    there are zero scattered plist files in ~/Library/Preferences.
    """

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else settings_path()
        self._root = self.path.parent if path is not None else app_data_dir()
        self._data: dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        assert_owned_path(self.path, self._root)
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
        assert_owned_path(self.path, self._root)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".qalam-settings-", dir=self.path.parent) as work:
            tmp = Path(work) / "settings.json"
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.path)
