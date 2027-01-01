"""Install a release tarball only after its SHA-256 matches the published manifest.

The deploy agent on each server downloaded ``release.tar`` from the artifact
mirror, wrote it straight over the live copy and unpacked it. When the
mirror's connection dropped, some servers saved a shorter file. A tar file
cut at a member boundary still unpacks without any error, just with the
last files missing, so those servers "installed" a broken release and
crashed on start.

The fix downloads to a temporary file, checks its size and SHA-256 against
the release manifest, retries a bad download a few times, and only then
moves it into place with an atomic rename and unpacks it. A release that
never verifies is refused and the running release is left untouched.
"""
from __future__ import annotations

import hashlib
import io
import os
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MAX_DOWNLOAD_ATTEMPTS = 3
HASH_CHUNK_BYTES = 64 * 1024
ARTIFACT_NAME = "release.tar"
UNPACK_DIR_NAME = "current"

# A download function takes the attempt number (1, 2, ...) and returns bytes.
Downloader = Callable[[int], bytes]


@dataclass(frozen=True)
class ReleaseManifest:
    """Published next to the artifact by the build pipeline."""
    version: str
    sha256: str
    size_bytes: int


class ArtifactVerificationError(Exception):
    """The downloaded artifact never matched the manifest; nothing was installed."""


def build_manifest(version: str, artifact: bytes) -> ReleaseManifest:
    """What the build pipeline publishes after building the artifact."""
    return ReleaseManifest(version, hashlib.sha256(artifact).hexdigest(), len(artifact))


def unpack(archive_path: Path, target_dir: Path) -> list[str]:
    """Unpack a tar into target_dir and return the file names in it."""
    target_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, mode="r:") as archive:
        # The "data" filter blocks absolute paths and "../" members; it exists
        # from Python 3.12 and in security updates of 3.10 and 3.11.
        if hasattr(tarfile, "data_filter"):
            archive.extractall(target_dir, filter="data")
        else:
            archive.extractall(target_dir)
        return sorted(member.name for member in archive.getmembers())


# --- the original, buggy installer ---------------------------------------------
def naive_install(download: Downloader, install_dir: Path) -> list[str]:
    """Original agent: overwrite the live artifact with whatever arrived, unpack it."""
    artifact_path = install_dir / ARTIFACT_NAME
    artifact_path.write_bytes(download(1))
    return unpack(artifact_path, install_dir / UNPACK_DIR_NAME)


# --- the fix -------------------------------------------------------------------
def file_sha256(path: Path) -> str:
    """SHA-256 of a file, read in chunks so large artifacts fit in memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        chunk = handle.read(HASH_CHUNK_BYTES)
        while chunk:
            digest.update(chunk)
            chunk = handle.read(HASH_CHUNK_BYTES)
    return digest.hexdigest()


def matches_manifest(path: Path, manifest: ReleaseManifest) -> bool:
    """Size first (cheap, catches truncation), then the full checksum."""
    if path.stat().st_size != manifest.size_bytes:
        return False
    return file_sha256(path) == manifest.sha256


def download_verified(download: Downloader, manifest: ReleaseManifest, install_dir: Path) -> Path:
    """Download to a temp file until it matches the manifest; return the temp path."""
    # The temp file lives in the same directory so the later rename is atomic.
    temp_path = install_dir / f".{ARTIFACT_NAME}.{manifest.version}.partial"
    for attempt in range(1, MAX_DOWNLOAD_ATTEMPTS + 1):
        temp_path.write_bytes(download(attempt))
        if matches_manifest(temp_path, manifest):
            return temp_path
        temp_path.unlink()
    raise ArtifactVerificationError(
        f"{manifest.version}: download did not match the manifest after "
        f"{MAX_DOWNLOAD_ATTEMPTS} attempts; keeping the running release")


def verified_install(download: Downloader, manifest: ReleaseManifest, install_dir: Path) -> list[str]:
    """Install only a verified artifact; on failure the old release stays in place."""
    temp_path = download_verified(download, manifest, install_dir)
    artifact_path = install_dir / ARTIFACT_NAME
    # os.replace is atomic: readers see the old file or the new one, never half.
    os.replace(temp_path, artifact_path)
    return unpack(artifact_path, install_dir / UNPACK_DIR_NAME)


# --- helpers used by tests to build releases -----------------------------------
def build_release_tar(files: dict[str, bytes]) -> bytes:
    """Build an uncompressed tar in memory from file name -> content."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def offset_of_member(artifact: bytes, name: str) -> int:
    """Byte offset where a member's header starts: a cut there leaves a valid tar."""
    with tarfile.open(fileobj=io.BytesIO(artifact), mode="r:") as archive:
        return archive.getmember(name).offset
