"""Quiet, fail-closed in-app self-updater for Qalam.

Rules enforced here:
- Only official HTTPS GitHub hosts are accepted for downloads and checksums.
- ``SHA256SUMS.txt`` is mandatory; installation refuses to proceed if missing
  or if the downloaded archive's SHA-256 does not match.
- On macOS, a running ``.app`` bundle is replaced atomically by a detached
  helper script that moves the previous bundle safely into ``~/.Trash`` and
  rolls back automatically if the swap fails, then relaunches.
- Offline/rate-limited checks fail quietly without interrupting the user.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import GITHUB_REPO, __version__

REPO = GITHUB_REPO
RELEASES = f"https://github.com/{REPO}/releases"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
ALLOWED_HOSTS = frozenset({
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
TIMEOUT = 9
_SHA_LINE = re.compile(r"^([a-fA-F0-9]{64})\s+\*?(.+?)\s*$")


class UpdateError(RuntimeError):
    """Raised when an update cannot be verified or safely installed."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag: str
    asset_name: str
    asset_url: str
    checksum_url: str
    notes: str = ""


def parts(version: str) -> list[int]:
    """"v1.2.10" -> [1, 2, 10]. Anything unparseable counts as zero."""
    out: list[int] = []
    for piece in str(version).strip().lstrip("vV").split("."):
        digits = "".join(c for c in piece if c.isdigit())
        out.append(int(digits) if digits else 0)
    return out


def is_newer(candidate: str, mine: str) -> bool:
    a, b = parts(candidate), parts(mine)
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else 0
        y = b[i] if i < len(b) else 0
        if x != y:
            return x > y
    return False


def validate_url(url: str) -> str:
    """Allow only HTTPS URLs hosted on official GitHub domains."""
    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ALLOWED_HOSTS:
        raise UpdateError(f"Blocked untrusted update URL: {host or url}")
    return url.strip()


def _request(url: str, timeout: int = TIMEOUT, accept: str = "*/*"):
    validate_url(url)
    req = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": f"qalam/{__version__}",
        },
    )
    return urllib.request.urlopen(req, timeout=timeout)


def _pick_macos_asset(assets: list[dict]) -> dict | None:
    """Prefer universal/arm64 macOS zip matching Qalam."""
    zips = [
        a for a in assets
        if str(a.get("name", "")).lower().endswith(".zip")
        and "qalam" in str(a.get("name", "")).lower()
    ]
    if not zips:
        return None
    for needle in ("universal", "arm64", "macos", ""):
        for asset in zips:
            if needle in str(asset.get("name", "")).lower():
                return asset
    return zips[0]


def _pick_checksum_asset(assets: list[dict]) -> dict | None:
    for a in assets:
        name = str(a.get("name", "")).lower()
        if name in ("sha256sums.txt", "checksums.txt"):
            return a
    return None


def parse_checksums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _SHA_LINE.match(line.strip())
        if not m:
            continue
        digest, raw_name = m.group(1).lower(), Path(m.group(2).strip()).name
        out[raw_name] = digest
    return out


def verify_sha256(file_path: Path, expected: str) -> bool:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower() == expected.strip().lower()


def _fetch_latest_via_redirect(timeout: int = TIMEOUT) -> ReleaseInfo | None:
    """Zero-API-quota fallback when api.github.com returns HTTP 403/429."""
    try:
        latest_page = f"{RELEASES}/latest"
        validate_url(latest_page)
        req = urllib.request.Request(latest_page, method="HEAD", headers={"User-Agent": f"qalam/{__version__}"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
        if "/releases/tag/" not in final_url:
            return None
        tag = final_url.rsplit("/releases/tag/", 1)[-1].split("?")[0].strip("/")
        version = tag.lstrip("vV")
        if not version:
            return None
        sums_url = f"{RELEASES}/download/{tag}/SHA256SUMS.txt"
        with _request(sums_url, timeout=timeout) as sresp:
            if sresp.status != 200:
                return None
            sums_text = sresp.read().decode("utf-8", "replace")
        assets = [
            {"name": name, "browser_download_url": f"{RELEASES}/download/{tag}/{name}"}
            for name in parse_checksums(sums_text)
        ]
        asset = _pick_macos_asset(assets) or {}
        return ReleaseInfo(
            version=version,
            tag=tag,
            asset_name=str(asset.get("name") or ""),
            asset_url=str(asset.get("browser_download_url") or ""),
            checksum_url=sums_url if asset else "",
            notes="",
        )
    except (urllib.error.URLError, OSError, ValueError, UpdateError):
        return None


def fetch_latest_release(timeout: int = TIMEOUT) -> ReleaseInfo | None:
    """Return latest GitHub release info, or None if unreachable."""
    try:
        with _request(LATEST_API, timeout=timeout,
                      accept="application/vnd.github+json") as resp:
            if resp.status != 200:
                return _fetch_latest_via_redirect(timeout)
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, ValueError, UpdateError):
        return _fetch_latest_via_redirect(timeout)
    tag = str(payload.get("tag_name") or "").strip()
    version = tag.lstrip("vV")
    if not version:
        return None
    assets = payload.get("assets") or []
    asset = _pick_macos_asset(assets) or {}
    sums = _pick_checksum_asset(assets) or {}
    return ReleaseInfo(
        version=version,
        tag=tag,
        asset_name=str(asset.get("name") or ""),
        asset_url=str(asset.get("browser_download_url") or ""),
        checksum_url=str(sums.get("browser_download_url") or ""),
        notes=str(payload.get("body") or ""),
    )


def latest(timeout: int = TIMEOUT) -> str:
    """The tag of the newest release, bare ('0.3.0'), or '' if unknown."""
    info = fetch_latest_release(timeout)
    return info.version if info else ""


def newer_than_mine(timeout: int = TIMEOUT) -> str:
    """The newer release's number, or '' when there is none or no answer."""
    found = latest(timeout)
    return found if found and is_newer(found, __version__) else ""


def current_app_bundle() -> Path | None:
    """Return the enclosing ``.app`` bundle path if running as a packaged Mac app."""
    exe = Path(sys.executable).resolve()
    for parent in exe.parents:
        if parent.suffix == ".app" and parent.is_dir():
            return parent
    return None


def can_self_replace(app_bundle: Path | None = None) -> bool:
    """True only when running inside a writable macOS .app bundle."""
    bundle = app_bundle or current_app_bundle()
    if bundle is None or sys.platform != "darwin":
        return False
    parent = bundle.parent
    return parent.exists() and os.access(parent, os.W_OK)


def download_and_verify(
    release: ReleaseInfo,
    dest_dir: Path,
    progress: Callable[[float, str], None] | None = None,
) -> Path:
    """Download release zip + SHA256SUMS.txt and fail closed on mismatch."""
    if not release.asset_url or not release.asset_name:
        raise UpdateError("No downloadable macOS archive found for this release.")
    if not release.checksum_url:
        raise UpdateError(
            "Release is missing SHA256SUMS.txt; refusing unverified install."
        )
    validate_url(release.asset_url)
    validate_url(release.checksum_url)
    dest_dir.mkdir(parents=True, exist_ok=True)

    if progress:
        progress(0.05, "Verifying release checksum list…")
    with _request(release.checksum_url, timeout=30) as resp:
        sums_text = resp.read().decode("utf-8", "replace")
    checksums = parse_checksums(sums_text)
    expected = checksums.get(release.asset_name)
    if not expected:
        raise UpdateError(
            f"SHA256SUMS.txt does not list {release.asset_name}; update cancelled."
        )

    archive = dest_dir / release.asset_name
    if progress:
        progress(0.15, f"Downloading {release.asset_name}…")
    with _request(release.asset_url, timeout=180) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with archive.open("wb") as out:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress and total:
                    frac = 0.15 + 0.70 * min(1.0, done / total)
                    progress(frac, f"Downloading {release.asset_name}…")

    if progress:
        progress(0.88, "Checking SHA-256 signature…")
    if not verify_sha256(archive, expected):
        raise UpdateError("SHA-256 mismatch! Refusing to install corrupted archive.")
    return archive


def build_swap_script(old_app: Path, new_app: Path, pid: int, trash_dir: Path) -> str:
    """Build a detached atomic swap script with rollback and relaunch."""
    return "\n".join([
        "#!/bin/sh",
        "set -eu",
        f"OLD={shlex.quote(str(old_app))}",
        f"NEW={shlex.quote(str(new_app))}",
        f"TRASH={shlex.quote(str(trash_dir))}",
        f"PID={int(pid)}",
        'mkdir -p "$TRASH"',
        'while kill -0 "$PID" 2>/dev/null; do sleep 0.2; done',
        'BACKUP="$TRASH/$(basename "$OLD") (backup $(date +%Y%m%d-%H%M%S))"',
        'xattr -dr com.apple.quarantine "$NEW" 2>/dev/null || true',
        'mv "$OLD" "$BACKUP"',
        'if ! mv "$NEW" "$OLD"; then',
        '  mv "$BACKUP" "$OLD"',
        '  exit 1',
        'fi',
        'open -n "$OLD" || true',
    ]) + "\n"


def install_update(
    release: ReleaseInfo,
    progress: Callable[[float, str], None] | None = None,
) -> str:
    """Download, verify, atomically replace the running .app, and relaunch."""
    bundle = current_app_bundle()
    if bundle is None:
        raise UpdateError(
            "Running from source — update with git pull or run the installer."
        )
    if not can_self_replace(bundle):
        raise UpdateError(
            f"Folder {bundle.parent} is read-only. Move Qalam.app to Applications first."
        )

    work = Path(tempfile.mkdtemp(prefix="qalam-update-"))
    archive = download_and_verify(release, work, progress=progress)

    if progress:
        progress(0.92, "Extracting update…")
    extracted = work / "extracted"
    extracted.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ditto", "-x", "-k", str(archive), str(extracted)],
        check=True,
    )
    apps = sorted(extracted.rglob("*.app"))
    if not apps:
        raise UpdateError("Update archive did not contain a .app bundle.")
    new_app = apps[0]
    macos_bin = new_app / "Contents" / "MacOS"
    if not macos_bin.is_dir() or not any(macos_bin.iterdir()):
        raise UpdateError("Extracted app bundle is missing its executable.")

    staged = bundle.parent / f".{bundle.name}.staging-{os.getpid()}"
    subprocess.run(["ditto", str(new_app), str(staged)], check=True)

    script_path = work / "apply-update.sh"
    script_path.write_text(
        build_swap_script(bundle, staged, os.getpid(), Path.home() / ".Trash"),
        encoding="utf-8",
    )
    os.chmod(script_path, 0o700)

    if progress:
        progress(0.98, "Restarting into updated Qalam…")
    subprocess.Popen(
        ["/bin/sh", str(script_path)],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return release.version
