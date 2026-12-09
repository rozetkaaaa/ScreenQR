#!/usr/bin/env python3
"""Generate ScreenQR `version.json` OTA manifest and `SHA256SUMS.txt`.

Pure-stdlib CLI script designed for both local releases and GitHub Actions.
Computes real streaming SHA-256 digests and exact file sizes for all existing
release artifacts and writes a schema-v1 `version.json` manifest matching
`contract_v110.md`.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Sequence

SCHEMA_VERSION = 1
APP_NAME = "ScreenQR"
DEFAULT_REPO = "rozetkaaaa/ScreenQR"
DEFAULT_RELEASE_NOTES = (
    "Cross-device OTA auto-update system, GitHub Pages PWA, built-in QR test mode."
)

# Ordered canonical asset match specs: (manifest_key, exact_names_priority, fallback_predicate)
ASSET_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("windows_exe", ("ScreenQR.exe",)),
    ("windows_zip", ("ScreenQR-windows-x64.zip",)),
    ("macos_zip", ("ScreenQR-macos-universal.zip",)),
    ("linux_tar", ("ScreenQR-linux-x64.tar.gz", "ScreenQR-linux-x86_64.tar.gz")),
    ("android_apk", ("ScreenQR-android.apk", "app-release.apk", "app-debug.apk")),
    ("ios_shortcut", ("ScreenQR-BackTap.shortcut",)),
)

_HASH_CHUNK_SIZE = 262144
_IGNORED_FILENAMES = frozenset({"version.json", "sha256sums.txt"})


def compute_sha256(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_HASH_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def detect_repo_version() -> str:
    """Read `__version__` from `desktop/screenqr/__init__.py` relative to this script."""
    repo_root = Path(__file__).resolve().parent.parent
    init_path = repo_root / "desktop" / "screenqr" / "__init__.py"
    if init_path.is_file():
        text = init_path.read_text(encoding="utf-8")
        match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, flags=re.MULTILINE)
        if match:
            return match.group(1).strip().lstrip("vV")
    return "1.1.0"


def _default_pwa_url(repo: str) -> str:
    parts = [p.strip() for p in repo.split("/") if p.strip()]
    if len(parts) == 2:
        owner, name = parts
        return f"https://{owner.lower()}.github.io/{name}/"
    return "https://rozetkaaaa.github.io/ScreenQR/"


def _discover_asset_files(assets_dir: Path | None) -> list[Path]:
    """Return sorted existing release artifact files under `assets_dir`."""
    if assets_dir is None or not assets_dir.is_dir():
        return []

    found: list[Path] = []
    for path in sorted(assets_dir.rglob("*"), key=lambda p: (len(p.parts), p.name.lower())):
        if not path.is_file():
            continue
        if path.name.lower() in _IGNORED_FILENAMES:
            continue
        if path.name.startswith(".") or path.suffix.lower() in (".part", ".tmp"):
            continue
        found.append(path)
    return found


def _fallback_match(key: str, candidate: Path) -> bool:
    lname = candidate.name.lower()
    if key == "windows_exe":
        return lname.endswith(".exe")
    if key == "windows_zip":
        return lname.endswith(".zip") and ("win" in lname or "windows" in lname)
    if key == "macos_zip":
        return lname.endswith(".zip") and ("macos" in lname or "darwin" in lname or "osx" in lname)
    if key == "linux_tar":
        return lname.endswith((".tar.gz", ".tgz")) and "linux" in lname
    if key == "android_apk":
        return lname.endswith(".apk")
    if key == "ios_shortcut":
        return lname.endswith(".shortcut")
    return False


def _match_canonical_assets(files: list[Path]) -> dict[str, Path]:
    """Map canonical manifest asset keys to discovered files."""
    matched: dict[str, Path] = {}
    used: set[Path] = set()

    for key, exact_names in ASSET_SPECS:
        chosen: Path | None = None
        for wanted in exact_names:
            wanted_lower = wanted.lower()
            for candidate in files:
                if candidate in used:
                    continue
                if candidate.name.lower() == wanted_lower:
                    chosen = candidate
                    break
            if chosen is not None:
                break

        if chosen is None:
            for candidate in files:
                if candidate in used:
                    continue
                if _fallback_match(key, candidate):
                    chosen = candidate
                    break

        if chosen is not None:
            matched[key] = chosen
            used.add(chosen)

    return matched


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def generate_manifest(
    *,
    version: str,
    tag: str | None = None,
    repo: str = DEFAULT_REPO,
    release_notes: str = DEFAULT_RELEASE_NOTES,
    assets_dir: Path | None = None,
    published_at: str | None = None,
    pwa_url: str | None = None,
    base_download_url: str | None = None,
) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """Build the `version.json` dict and sorted `(sha256, filename)` pairs."""
    clean_version = version.strip().lstrip("vV")
    if not clean_version:
        raise ValueError("Version must be non-empty.")

    clean_tag = (tag.strip() if tag else f"v{clean_version}")
    clean_repo = repo.strip() or DEFAULT_REPO
    timestamp = (
        published_at.strip()
        if published_at
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    resolved_pwa_url = (pwa_url.strip() if pwa_url else _default_pwa_url(clean_repo))
    download_base = (
        base_download_url.strip().rstrip("/")
        if base_download_url
        else f"https://github.com/{clean_repo}/releases/download/{clean_tag}"
    )

    files = _discover_asset_files(assets_dir)
    digests_by_path: dict[Path, tuple[str, int]] = {}
    for file_path in files:
        digests_by_path[file_path] = (compute_sha256(file_path), file_path.stat().st_size)

    canonical_map = _match_canonical_assets(files)
    assets_obj: dict[str, dict[str, Any]] = {}
    for key, _exact in ASSET_SPECS:
        file_path = canonical_map.get(key)
        if file_path is None:
            continue
        sha256_hex, size_bytes = digests_by_path[file_path]
        assets_obj[key] = {
            "name": file_path.name,
            "url": f"{download_base}/{file_path.name}",
            "sha256": sha256_hex,
            "size": int(size_bytes),
        }

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "app": APP_NAME,
        "version": clean_version,
        "tag": clean_tag,
        "repo": clean_repo,
        "published_at": timestamp,
        "release_page_url": f"https://github.com/{clean_repo}/releases/tag/{clean_tag}",
        "pwa_url": resolved_pwa_url,
        "release_notes": release_notes.strip(),
        "assets": assets_obj,
    }

    # Deduplicate by filename for SHA256SUMS.txt, sorted deterministically
    checksums_by_name: dict[str, str] = {}
    for file_path in files:
        sha256_hex, _ = digests_by_path[file_path]
        checksums_by_name.setdefault(file_path.name, sha256_hex)
    checksum_rows = [
        (checksums_by_name[name], name) for name in sorted(checksums_by_name.keys(), key=str.lower)
    ]

    return manifest, checksum_rows


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate ScreenQR version.json OTA manifest and SHA256SUMS.txt."
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Release SemVer (e.g. 1.1.0). Defaults to desktop/screenqr/__init__.py __version__.",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Git release tag (e.g. v1.1.0). Defaults to v<version>.",
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help=f"GitHub repository slug (default: {DEFAULT_REPO}).",
    )
    parser.add_argument(
        "--release-notes",
        default=DEFAULT_RELEASE_NOTES,
        help="Short release notes text embedded in version.json.",
    )
    parser.add_argument(
        "--release-notes-file",
        default=None,
        help="Optional path to a UTF-8 file containing release notes (overrides --release-notes).",
    )
    parser.add_argument(
        "--published-at",
        default=None,
        help="Optional ISO-8601 UTC timestamp (defaults to current UTC time).",
    )
    parser.add_argument(
        "--pwa-url",
        default=None,
        help="Override public GitHub Pages PWA URL.",
    )
    parser.add_argument(
        "--base-download-url",
        default=None,
        help="Override asset download URL prefix.",
    )
    parser.add_argument(
        "--assets-dir",
        default=None,
        help="Directory containing built release assets to hash and index.",
    )
    parser.add_argument(
        "--output",
        default="version.json",
        help="Output path for version.json (default: version.json).",
    )
    parser.add_argument(
        "--sha256sums-output",
        default=None,
        help="Optional output path for SHA256SUMS.txt.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    version = args.version if args.version else detect_repo_version()
    notes = args.release_notes
    if args.release_notes_file:
        notes = Path(args.release_notes_file).read_text(encoding="utf-8").strip()

    assets_dir = Path(args.assets_dir).resolve() if args.assets_dir else None
    manifest, checksum_rows = generate_manifest(
        version=version,
        tag=args.tag,
        repo=args.repo,
        release_notes=notes,
        assets_dir=assets_dir,
        published_at=args.published_at,
        pwa_url=args.pwa_url,
        base_download_url=args.base_download_url,
    )

    output_path = Path(args.output)
    _atomic_write_text(output_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    if args.sha256sums_output:
        sums_path = Path(args.sha256sums_output)
        lines = [f"{digest}  {name}" for digest, name in checksum_rows]
        content = ("\n".join(lines) + "\n") if lines else ""
        _atomic_write_text(sums_path, content)

    print(
        f"[generate_version_manifest] Wrote {output_path} "
        f"(version={manifest['version']}, tag={manifest['tag']}, "
        f"assets={len(manifest['assets'])}, checksums={len(checksum_rows)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
