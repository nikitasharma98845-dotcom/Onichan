#!/usr/bin/env python3
"""Provision the pinned, slim Hermes Agent source tree used by the generation worker."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import tarfile
import tempfile
import urllib.request
from pathlib import Path, PurePosixPath

import certifi

COMMIT = "e8c97320ac8691d4de92af49f98459f9ef9ddb08"
ARCHIVE_URL = f"https://codeload.github.com/NousResearch/hermes-agent/tar.gz/{COMMIT}"
ARCHIVE_SHA256 = "64f49146525ad21e63e4a9b0cf3418a35ead2173989a94c7b5e1304078625cf9"
MANIFEST_NAME = ".source-manifest.json"
MANIFEST_SHA256 = "4f3604747ddf142d309a8a8a68002215358b159c5abb715cfc3cd77d235bf9be"
MAX_ARCHIVE_BYTES = 90 * 1024 * 1024
MAX_EXTRACTED_BYTES = 150 * 1024 * 1024
MAX_MEMBERS = 100_000

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "runtime" / "hermes"
RUNTIME_DIR = DESTINATION.parent

SOURCE_DIRS = {
    "agent",
    "hermes_cli",
    "hermes_platform",
    "providers",
    "skills",
    "tools",
    "assets",
    "cron",
    "gateway",
}
OMIT_COMPONENTS = {
    ".git",
    ".github",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "__pycache__",
    "node_modules",
    "tests",
    "test",
    "examples",
    "example",
    "docs",
    "doc",
    "website",
    "apps",
    "desktop",
    "evals",
    "optional-mcps",
    "optional-skills",
    "plugins",
    "plugin-catalog",
    "pm",
    "scripts",
    "web",
    "tui_gateway",
    "ui-tui",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _matches_manifest(path: Path) -> bool:
    try:
        manifest_path = path / MANIFEST_NAME
        if _sha256(manifest_path) != MANIFEST_SHA256:
            return False
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return False
        if (
            manifest.get("commit") != COMMIT
            or manifest.get("archive_url") != ARCHIVE_URL
            or manifest.get("archive_sha256") != ARCHIVE_SHA256
        ):
            return False
        files = manifest.get("files")
        if not isinstance(files, dict) or not files:
            return False
        actual = {
            file.relative_to(path).as_posix()
            for file in path.rglob("*")
            if file.is_file() and file.name != MANIFEST_NAME
        }
        if actual != set(files):
            return False
        for relative, digest in files.items():
            parts = PurePosixPath(relative).parts
            if not parts or PurePosixPath(relative).is_absolute() or ".." in parts:
                return False
            file = path.joinpath(*parts)
            if not file.is_file() or _sha256(file) != digest:
                return False
        return (path / "LICENSE").is_file() and (path / "run_agent.py").is_file()
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


def _download(path: Path) -> None:
    request = urllib.request.Request(
        ARCHIVE_URL,
        headers={"User-Agent": "Hermes-runtime-source-provisioner/1.0"},
    )
    digest = hashlib.sha256()
    total = 0
    # Standalone CPython's compiled-in CA location does not exist on NixOS.
    # Keep HTTPS verification enabled with the project's locked CA bundle.
    tls_context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(request, timeout=60, context=tls_context) as response, path.open("wb") as output:
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            total += len(block)
            if total > MAX_ARCHIVE_BYTES:
                raise RuntimeError("Hermes source archive exceeds the safety limit.")
            digest.update(block)
            output.write(block)
    if digest.hexdigest() != ARCHIVE_SHA256:
        raise RuntimeError("Hermes source archive checksum mismatch.")


def _selected(relative: tuple[str, ...]) -> bool:
    if relative == ("LICENSE",):
        return True
    if not relative or any(part.startswith(".") or part in OMIT_COMPONENTS for part in relative):
        return False
    if relative[0] == "gateway" and len(relative) > 1 and relative[1] in {
        "assets",
        "builtin_hooks",
        "platforms",
    }:
        return False
    if relative[0] in SOURCE_DIRS:
        return True
    return len(relative) == 1 and relative[0].endswith(".py")


def _extract(archive: Path, staging: Path) -> None:
    total = 0
    member_count = 0
    expected_prefix = f"hermes-agent-{COMMIT}"
    with tarfile.open(archive, mode="r:gz") as bundle:
        for member in bundle:
            member_count += 1
            if member_count > MAX_MEMBERS:
                raise RuntimeError("Hermes source archive has too many entries.")
            raw = PurePosixPath(member.name)
            if raw.is_absolute() or not raw.parts or ".." in raw.parts or raw.parts[0] != expected_prefix:
                raise RuntimeError("Hermes source archive contains an unsafe path.")
            relative = raw.parts[1:]
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise RuntimeError("Hermes source archive contains an unsupported entry.")
            if member.isdir() or not member.isfile() or not _selected(relative):
                continue
            total += member.size
            if member.size < 0 or total > MAX_EXTRACTED_BYTES:
                raise RuntimeError("Hermes source tree exceeds the extraction safety limit.")
            target = staging.joinpath(*relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            source = bundle.extractfile(member)
            if source is None:
                raise RuntimeError("Hermes source archive has an unreadable file.")
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
    if not (staging / "LICENSE").is_file() or not (staging / "run_agent.py").is_file():
        raise RuntimeError("Hermes source archive is missing required runtime files.")
    manifest = {
        "commit": COMMIT,
        "archive_url": ARCHIVE_URL,
        "archive_sha256": ARCHIVE_SHA256,
        "files": {
            file.relative_to(staging).as_posix(): _sha256(file)
            for file in sorted(staging.rglob("*"))
            if file.is_file()
        },
    }
    (staging / MANIFEST_NAME).write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    if _matches_manifest(DESTINATION):
        print(f"[setup-hermes-runtime] verified Hermes source at {DESTINATION}")
        return
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".hermes-source-", dir=RUNTIME_DIR) as temp:
        temp_path = Path(temp)
        archive = temp_path / "hermes-agent.tar.gz"
        staging = temp_path / "tree"
        staging.mkdir()
        _download(archive)
        _extract(archive, staging)
        if not _matches_manifest(staging):
            raise RuntimeError("Provisioned Hermes source failed integrity validation.")
        if DESTINATION.exists():
            shutil.rmtree(DESTINATION)
        os.replace(staging, DESTINATION)
    print(f"[setup-hermes-runtime] installed verified Hermes source at {DESTINATION}")


if __name__ == "__main__":
    main()