"""Reference-mode sources (decision D-008): read originals in place; never copy or write near them.

A source is identified by absolute path + size + mtime_ns + a partial content hash (BLAKE2b over
size and three 1 MiB samples: head, middle, tail). Hashing reads at most 3 MiB, so it's fast even
on a slow NTFS mount, and catches re-encodes/overwrites that keep the same size.
"""

from __future__ import annotations

import hashlib
import os
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel

SAMPLE = 1024 * 1024
HASH_SCHEME = "b2-3x1M"


class SourceStatus(StrEnum):
    ok = "ok"
    missing = "missing"  # path gone / unreadable (e.g. Windows partition not mounted)
    changed = "changed"  # size, mtime or partial hash differs


class SourceFingerprint(BaseModel):
    path: str  # absolute, resolved
    size_bytes: int
    mtime_ns: int
    partial_hash: str  # "<scheme>:<hex>"


def partial_hash(path: Path, size: int | None = None) -> str:
    size = path.stat().st_size if size is None else size
    h = hashlib.blake2b(digest_size=16)
    h.update(size.to_bytes(8, "little"))
    offsets = sorted({0, max(0, size // 2 - SAMPLE // 2), max(0, size - SAMPLE)})
    with open(path, "rb") as f:  # read-only; works on ro mounts
        for off in offsets:
            f.seek(off)
            h.update(f.read(SAMPLE))
    return f"{HASH_SCHEME}:{h.hexdigest()}"


def fingerprint(path: str | Path) -> SourceFingerprint:
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file():
        raise FileNotFoundError(p)
    if not os.access(p, os.R_OK):
        raise PermissionError(f"cannot read {p}")
    st = p.stat()
    return SourceFingerprint(
        path=str(p), size_bytes=st.st_size, mtime_ns=st.st_mtime_ns,
        partial_hash=partial_hash(p, st.st_size),
    )


def check_source(ref: SourceFingerprint, *, rehash: bool = False) -> SourceStatus:
    """Cheap check (stat only) by default; `rehash=True` also re-reads the samples."""
    p = Path(ref.path)
    try:
        st = p.stat()
    except OSError:
        return SourceStatus.missing
    if not p.is_file() or not os.access(p, os.R_OK):
        return SourceStatus.missing
    if st.st_size != ref.size_bytes or st.st_mtime_ns != ref.mtime_ns:
        return SourceStatus.changed
    if rehash:
        try:
            if partial_hash(p, st.st_size) != ref.partial_hash:
                return SourceStatus.changed
        except OSError:
            return SourceStatus.missing
    return SourceStatus.ok


class SourceUnavailable(RuntimeError):
    def __init__(self, ref: SourceFingerprint, status: SourceStatus):
        self.status = status
        hint = (
            "Is the Windows partition mounted?" if status == SourceStatus.missing
            else "The file was modified or replaced since ingest; re-ingest it."
        )
        super().__init__(f"source {status.value}: {ref.path}. {hint}")


def require_source(ref: SourceFingerprint, *, rehash: bool = True) -> None:
    status = check_source(ref, rehash=rehash)
    if status != SourceStatus.ok:
        raise SourceUnavailable(ref, status)
