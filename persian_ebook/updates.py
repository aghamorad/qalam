"""Discover stable Qalam releases. An archive hash is not publisher signing.
Never replace the live app, remove quarantine, or quit Qalam from this module.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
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
ALLOWED_HOSTS = frozenset({"github.com", "api.github.com", "objects.githubusercontent.com",
                           "release-assets.githubusercontent.com"})
TIMEOUT = 9
_SHA_LINE = re.compile(r"^([a-fA-F0-9]{64})\s+\*?([^/\\\s]+)$")
_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}\Z")
MAX_ARCHIVE = 1024 ** 3


class UpdateError(RuntimeError):
    """Update candidate could not be verified."""


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag: str
    asset_name: str
    asset_url: str
    checksum_url: str
    notes: str = ""
    asset_sha256: str = ""  # pinned when reviewed, not filled from a later download


def parts(version: str) -> list[int]:
    bare = str(version).removeprefix("v")
    return [int(x) for x in bare.split(".")] if _TAG.fullmatch("v" + bare) else []


def is_newer(candidate: str, mine: str) -> bool:
    a, b = parts(candidate), parts(mine)
    return bool(a and b and a > b)


def release_page(release: ReleaseInfo) -> str:
    if not _TAG.fullmatch(release.tag) or release.tag != f"v{release.version}":
        raise UpdateError("Expected an exact stable Qalam version.")
    return f"{RELEASES}/tag/{release.tag}"


def validate_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc not in ALLOWED_HOSTS or
            any(ord(c) < 33 for c in url)):
        raise UpdateError("Refusing untrusted release address.")
    return url


def _allowed_hop(source: str, target: str) -> str:
    validate_url(source)
    validate_url(target)
    s, t = urllib.parse.urlsplit(source), urllib.parse.urlsplit(target)
    if (source == RELEASES + "/latest" and t.netloc == "github.com" and
            target.startswith(RELEASES + "/tag/") and _TAG.fullmatch(target[len(RELEASES + "/tag/"):])):
        return target
    cdn = {"objects.githubusercontent.com", "release-assets.githubusercontent.com"}
    if ((s.netloc in cdn or (s.netloc == "github.com" and
            s.path.startswith(f"/{REPO}/releases/download/"))) and t.netloc in cdn):
        return target
    raise UpdateError("Unexpected release redirect.")


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers,
                                        _allowed_hop(req.full_url, newurl))


def _request(url: str, timeout: int = TIMEOUT, accept: str = "*/*", method: str = "GET"):
    req = urllib.request.Request(validate_url(url), method=method, headers={
        "Accept": accept, "User-Agent": f"qalam/{__version__}"})
    resp = urllib.request.build_opener(_ReleaseRedirect()).open(req, timeout=timeout)
    if resp.status != 200:
        resp.close()
        raise UpdateError("Release service did not return a complete response.")
    return resp


def _read_text(resp, limit: int) -> str:
    body = resp.read(limit + 1)
    if len(body) > limit:
        raise UpdateError("Release metadata is unexpectedly large.")
    return body.decode("utf-8")


def _names(tag):
    arch = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x86_64",
            "amd64": "x86_64"}.get(platform.machine().lower())
    return [f"Qalam-{tag}-macos-{a}.zip" for a in (arch, "universal", "universal2")] if arch else []


def parse_checksums(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        m = _SHA_LINE.fullmatch(line.strip())
        if m:
            digest, name = m[1].lower(), m[2]
            if name in out:
                raise UpdateError("Ambiguous duplicate archive checksum.")
            out[name] = digest
    return out


def verify_sha256(file_path: Path, expected: str) -> bool:
    with file_path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected.lower()


def _info(tag, assets, notes=""):
    if not isinstance(tag, str) or not _TAG.fullmatch(tag) or not isinstance(assets, list):
        return None
    prefix = f"{RELEASES}/download/{tag}/"
    names = [a.get("name") for a in assets if isinstance(a, dict) and
             isinstance(a.get("name"), str) and a.get("browser_download_url") == prefix + a["name"]]
    name = next((n for n in _names(tag) if names.count(n) == 1), "")
    sums = prefix + "SHA256SUMS.txt" if names.count("SHA256SUMS.txt") == 1 else ""
    row = next((a for a in assets if isinstance(a, dict) and a.get("name") == name
                and a.get("browser_download_url") == prefix + name), {})
    digest = str(row.get("digest") or "").removeprefix("sha256:").lower()
    return ReleaseInfo(tag[1:], tag, name, prefix + name if name else "", sums, str(notes or ""),
                       digest if re.fullmatch(r"[a-f0-9]{64}", digest) else "")


def _fetch_latest_via_redirect(timeout: int = TIMEOUT):
    try:
        with _request(f"{RELEASES}/latest", timeout=timeout, method="HEAD") as resp:
            page = resp.geturl()
        tag = page.rsplit("/", 1)[-1]
        if not _TAG.fullmatch(tag) or page != f"{RELEASES}/tag/{tag}":
            return None
        prefix = f"{RELEASES}/download/{tag}/"
        with _request(prefix + "SHA256SUMS.txt", timeout=timeout) as resp:
            manifest = parse_checksums(_read_text(resp, 65536))
        return _info(tag, [{"name": n, "browser_download_url": prefix+n, "digest": manifest.get(n,"")}
                           for n in [*manifest, "SHA256SUMS.txt"]])
    except (OSError, ValueError, UpdateError):
        return None


def fetch_latest_release(timeout: int = TIMEOUT) -> ReleaseInfo | None:
    try:
        with _request(LATEST_API, timeout=timeout, accept="application/vnd.github+json") as resp:
            data = json.loads(_read_text(resp, 2 << 20))
        if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
            return None
        return _info(data.get("tag_name"), data.get("assets", []), data.get("body"))
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            return _fetch_latest_via_redirect(timeout)
        return None
    except (OSError, ValueError, UpdateError):
        return None


def latest(timeout: int = TIMEOUT) -> str:
    info = fetch_latest_release(timeout)
    return info.version if info else ""


def newer_than_mine(timeout: int = TIMEOUT) -> str:
    found = latest(timeout)
    return found if is_newer(found, __version__) else ""


def can_self_replace(app_bundle: Path | None = None) -> bool:
    # Current distribution is ad-hoc signed. A checksum supplied beside it
    # verifies bytes, not a separately authenticated Developer ID or notarization.
    return False


def install_update(release: ReleaseInfo, progress=None) -> str:
    raise UpdateError("Automatic replacement is disabled. Review the official release: " +
                      release_page(release))


def download_and_verify(release: ReleaseInfo, dest_dir: Path,
                        progress: Callable[[float, str], None] | None = None) -> Path:
    """Optional download-only helper. Never execute, unpack or overwrite anything."""
    if not release.checksum_url:
        raise UpdateError("Missing SHA256SUMS.txt.")
    release_page(release)
    prefix = f"{RELEASES}/download/{release.tag}/"
    if (release.asset_name not in _names(release.tag) or
            release.asset_url != prefix + release.asset_name or
            release.checksum_url != prefix + "SHA256SUMS.txt"):
        raise UpdateError("Unexpected release archive, architecture or checksum source.")
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = dest_dir / release.asset_name
    if os.path.lexists(archive):
        raise UpdateError("Archive already exists; choose an empty destination.")
    if progress:
        progress(0.05, "Reading release checksums…")
    with _request(release.checksum_url, timeout=30) as resp:
        expected = parse_checksums(_read_text(resp, 65536)).get(release.asset_name)
    if not expected or expected != release.asset_sha256:
        raise UpdateError("Checksum unavailable or changed since review; check the release again.")
    with tempfile.TemporaryDirectory(prefix=".qalam-download-", dir=dest_dir) as work:
        part = Path(work) / "download"
        h = hashlib.sha256()
        with _request(release.asset_url, timeout=180) as resp, part.open("xb") as out:
            raw = resp.headers.get("Content-Length")
            if raw is not None and (not raw.isdecimal() or not 0 < int(raw) <= MAX_ARCHIVE):
                raise UpdateError("Invalid archive length.")
            expected_size = int(raw) if raw is not None else None
            size = 0
            for chunk in iter(lambda: resp.read(1 << 16), b""):
                size += len(chunk)
                if size > MAX_ARCHIVE or (expected_size is not None and size > expected_size):
                    raise UpdateError("Archive exceeded expected size.")
                h.update(chunk); out.write(chunk)
                if progress and expected_size:
                    progress(0.15 + 0.7 * size / expected_size, "Downloading release archive…")
        if not size or (expected_size is not None and size != expected_size) or h.hexdigest() != expected:
            raise UpdateError("Incomplete download or SHA-256 mismatch; nothing saved.")
        try:
            os.link(part, archive)
        except FileExistsError as e:
            raise UpdateError("Archive already exists; original was preserved.") from e
    return archive
