import os
import shutil
import stat

import pytest

from studio.media.source_ref import (
    SourceStatus,
    SourceUnavailable,
    check_source,
    fingerprint,
    partial_hash,
    require_source,
)


@pytest.fixture
def clip(tmp_path):
    d = tmp_path / "Windows Drive" / "VALORANT clips (raw)"
    d.mkdir(parents=True)
    f = d / "2026-12-07 21-04-33 ace 'clutch'.mkv"
    f.write_bytes(os.urandom(5 * 1024 * 1024))
    return f


def test_fingerprint_roundtrip(clip):
    ref = fingerprint(clip)
    assert ref.path == str(clip.resolve()) and " " in ref.path
    assert ref.size_bytes == 5 * 1024 * 1024
    assert ref.partial_hash.startswith("b2-3x1M:")
    assert check_source(ref, rehash=True) is SourceStatus.ok


def test_missing_when_deleted_or_unmounted(clip):
    ref = fingerprint(clip)
    clip.unlink()
    assert check_source(ref) is SourceStatus.missing
    with pytest.raises(SourceUnavailable, match="mounted"):
        require_source(ref)


def test_changed_on_size_or_mtime(clip):
    ref = fingerprint(clip)
    with open(clip, "ab") as f:
        f.write(b"x")
    assert check_source(ref) is SourceStatus.changed


def test_changed_on_same_size_same_mtime_rewrite(clip):
    """In-place overwrite with mtime restored: only the hash can catch it."""
    ref = fingerprint(clip)
    st = clip.stat()
    with open(clip, "r+b") as f:
        f.write(b"\0" * 1024)  # head sample
    os.utime(clip, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert check_source(ref) is SourceStatus.ok  # stat-only can't tell
    assert check_source(ref, rehash=True) is SourceStatus.changed


def test_partial_hash_small_file(tmp_path):
    f = tmp_path / "tiny.bin"
    f.write_bytes(b"abc")
    assert partial_hash(f) == partial_hash(f)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unreadable_is_missing(clip):
    ref = fingerprint(clip)
    clip.chmod(0)
    try:
        assert check_source(ref) is SourceStatus.missing
    finally:
        clip.chmod(stat.S_IRUSR | stat.S_IWUSR)


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_reference_ingest_from_readonly_dir_with_spaces(storage, fixture_path, tmp_path):
    """Simulates the mounted Windows partition: read-only dir, spaces/quotes in names."""
    from studio.media.ingest import ingest_file

    ro = tmp_path / "mnt" / "win data" / "Clips"
    ro.mkdir(parents=True)
    src = ro / "VALORANT 2026.12.07 - 21.04 'ace'.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    src.chmod(0o444)
    ro.chmod(0o555)
    try:
        res = ingest_file(src, "p1")  # default = reference
        assert res.source_mode == "reference"
        assert res.source_path == str(src.resolve())
        assert res.original_filename == src.name
        assert sorted(p.name for p in ro.iterdir()) == [src.name], "nothing written next to source"
        assert not any((storage / "projects" / "p1" / "source").iterdir()), "no copy made"
        assert os.path.getsize(res.proxy_path) > 0 and os.path.getsize(res.contact_sheet_path) > 0
        assert check_source(res.source, rehash=True) is SourceStatus.ok
    finally:
        ro.chmod(0o755)


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_extract_refuses_changed_source(storage, fixture_path, tmp_path):
    from studio.media.ingest import extract_range

    src = tmp_path / "clip.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    ref = fingerprint(src)
    with open(src, "ab") as f:
        f.write(b"junk")
    with pytest.raises(SourceUnavailable, match="changed"):
        extract_range(src, "p1", "a1", 1000, 2000, ref=ref)


def test_free_space_counts_only_written_bytes(storage, fixture_path, monkeypatch):
    """Reference mode must not count the (possibly huge) source toward needed bytes."""
    from studio.media import ingest as ing

    seen = {}

    def fake_guard(path, needed_bytes=0, min_free=None):
        seen["needed"] = needed_bytes
        raise RuntimeError("stop")

    monkeypatch.setattr(ing, "ensure_free_space", fake_guard)
    big = fixture_path("cfr_720p30_2a.mkv")
    info = ing.probe(big)
    with pytest.raises(RuntimeError, match="stop"):
        ing.ingest_file(big, "p1", mode="reference")
    assert seen["needed"] == ing.estimate_proxy_bytes(info)
    with pytest.raises(RuntimeError, match="stop"):
        ing.ingest_file(big, "p1", mode="copy")
    assert seen["needed"] == ing.estimate_proxy_bytes(info) + big.stat().st_size
