"""Testy skanera bez bazy: atrapa repozytorium w pamięci i prawdziwe pliki obrazów w tmp_path."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import imagehash
import pytest
from helpers import FakeStore, base_image
from photo_core import ProcessingStatus
from photo_scanner import analysis
from photo_scanner.files import is_supported_image
from photo_scanner.scan import ScanSummary, scan_directory
from PIL import Image


def hamming(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def _by_name(store: FakeStore) -> dict[str, object]:
    return {Path(key).name: rec for key, rec in store.records.items()}


def _exif_orientation_6(img: Image.Image) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6
    return exif.tobytes()


def test_duplicates_have_equal_sha256(photos_dir, make_jpeg, fake_store):
    original = make_jpeg(photos_dir / "a.jpg", base_image())
    shutil.copyfile(original, photos_dir / "b.jpg")

    summary = scan_directory(photos_dir, fake_store)

    recs = _by_name(fake_store)
    assert summary.seen == 2 and summary.processed == 2
    assert recs["a.jpg"].sha256 == recs["b.jpg"].sha256
    assert len(recs["a.jpg"].sha256) == 64


def test_rescaled_copy_has_close_phash(photos_dir, make_jpeg, fake_store):
    img = base_image()
    make_jpeg(photos_dir / "orig.jpg", img)
    make_jpeg(photos_dir / "small.jpg", img.resize((320, 240), Image.Resampling.LANCZOS), 60)
    make_jpeg(photos_dir / "other.jpg", base_image(seed=999))

    scan_directory(photos_dir, fake_store)
    recs = _by_name(fake_store)

    assert recs["orig.jpg"].sha256 != recs["small.jpg"].sha256
    near = hamming(recs["orig.jpg"].phash, recs["small.jpg"].phash)
    far = hamming(recs["orig.jpg"].phash, recs["other.jpg"].phash)
    assert near <= 10
    assert far > near + 10


def test_corrupt_file_is_error_and_does_not_stop_scan(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "good.jpg", base_image())
    (photos_dir / "corrupt.jpg").write_bytes(b"\x00" * 512)
    make_jpeg(photos_dir / "zz_after.jpg", base_image(seed=3))

    summary = scan_directory(photos_dir, fake_store)

    recs = _by_name(fake_store)
    assert summary.seen == 3
    assert summary.processed == 2
    assert summary.errors == 1
    bad = recs["corrupt.jpg"]
    assert bad.status == ProcessingStatus.ERROR
    assert bad.error is not None and bad.error.startswith("UnidentifiedImageError")
    assert bad.phash is None
    assert recs["good.jpg"].status == ProcessingStatus.SCANNED
    assert recs["zz_after.jpg"].status == ProcessingStatus.SCANNED


def test_exif_orientation_does_not_change_phash_after_normalization(
    photos_dir, make_jpeg, fake_store
):
    upright = base_image()
    # Piksele zapisane obrócone o 90 stopni, z tagiem Orientation=6 (obrót 90 CW przy wyświetlaniu).
    stored = upright.transpose(Image.Transpose.ROTATE_90)
    make_jpeg(photos_dir / "rotated_exif.jpg", stored, exif=_exif_orientation_6(stored))
    make_jpeg(photos_dir / "upright.jpg", upright)

    scan_directory(photos_dir, fake_store)
    recs = _by_name(fake_store)

    assert hamming(recs["rotated_exif.jpg"].phash, recs["upright.jpg"].phash) <= 10
    assert (recs["rotated_exif.jpg"].width, recs["rotated_exif.jpg"].height) == (640, 480)


def test_raw_rotated_pixels_would_have_different_phash():
    """Kontrola testu powyżej: bez normalizacji hash obróconych pikseli jest daleko od oryginału."""
    upright = base_image()
    rotated = upright.transpose(Image.Transpose.ROTATE_90)
    assert hamming(str(imagehash.phash(upright)), str(imagehash.phash(rotated))) > 10


def test_gif_is_animated(photos_dir, make_gif, make_jpeg, fake_store):
    make_gif(photos_dir / "anim.gif", frames=3)
    make_jpeg(photos_dir / "still.jpg", base_image())

    scan_directory(photos_dir, fake_store)
    recs = _by_name(fake_store)

    assert recs["anim.gif"].is_animated is True
    assert recs["still.jpg"].is_animated is False


def test_uniform_image_has_low_contrast_and_sharpness(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "uniform.jpg", Image.new("RGB", (640, 480), (128, 128, 128)))
    make_jpeg(photos_dir / "detailed.jpg", base_image())

    scan_directory(photos_dir, fake_store)
    recs = _by_name(fake_store)

    assert recs["uniform.jpg"].contrast < 1.0
    assert recs["uniform.jpg"].sharpness < 1.0
    assert recs["detailed.jpg"].contrast > 20
    assert recs["detailed.jpg"].sharpness > recs["uniform.jpg"].sharpness


def test_origin_hints_whatsapp_and_no_exif(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "IMG-20240101-WA0001.jpg", base_image())
    make_jpeg(photos_dir / "plain.jpg", base_image(seed=2))

    scan_directory(photos_dir, fake_store)
    recs = _by_name(fake_store)

    assert recs["IMG-20240101-WA0001.jpg"].origin_hints == ["WA", "no_exif"]
    assert recs["plain.jpg"].origin_hints == ["no_exif"]


def test_temp_and_unsupported_files_are_ignored(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "keep.jpg", base_image())
    names = ("~$doc.jpg", ".DS_Store", "._keep.jpg", "partial.jpg.tmp", "notes.txt", "clip.mp4")
    for name in names:
        (photos_dir / name).write_bytes(b"not an image")

    summary = scan_directory(photos_dir, fake_store)

    assert summary.seen == 1
    assert list(fake_store.records) == [str((photos_dir / "keep.jpg").resolve())]


def test_is_supported_image_filter():
    assert is_supported_image(Path("a.JPG"))
    assert is_supported_image(Path("a.tiff"))
    assert not is_supported_image(Path("~$a.jpg"))
    assert not is_supported_image(Path("._a.png"))
    assert is_supported_image(Path("a.heic"))
    assert not is_supported_image(Path("a.mp4"))


def test_second_run_skips_unchanged_without_hashing(photos_dir, make_jpeg, fake_store, monkeypatch):
    make_jpeg(photos_dir / "a.jpg", base_image())
    make_jpeg(photos_dir / "b.jpg", base_image(seed=5))
    scan_directory(photos_dir, fake_store)
    count_after_first = len(fake_store.records)

    calls: list[Path] = []
    real = analysis.sha256_file

    def counting(path: Path) -> str:
        calls.append(path)
        return real(path)

    monkeypatch.setattr(analysis, "sha256_file", counting)
    second = scan_directory(photos_dir, fake_store)

    assert second == ScanSummary(seen=2, processed=0, skipped=2, errors=0)
    assert calls == []
    assert len(fake_store.records) == count_after_first


def test_changed_file_is_reprocessed(photos_dir, make_jpeg, fake_store):
    path = make_jpeg(photos_dir / "a.jpg", base_image())
    scan_directory(photos_dir, fake_store)
    old_sha = next(iter(fake_store.records.values())).sha256

    make_jpeg(path, base_image(seed=42))
    second = scan_directory(photos_dir, fake_store)

    assert second.processed == 1 and second.skipped == 0
    assert next(iter(fake_store.records.values())).sha256 != old_sha


def test_scan_does_not_modify_source_directory(photos_dir, make_jpeg, make_gif, fake_store):
    make_jpeg(photos_dir / "a.jpg", base_image())
    make_gif(photos_dir / "b.gif")
    (photos_dir / "bad.jpg").write_bytes(b"\x00" * 64)

    def snapshot() -> dict[str, tuple[bytes, int]]:
        return {
            p.name: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in sorted(photos_dir.iterdir())
        }

    before = snapshot()
    scan_directory(photos_dir, fake_store)
    assert snapshot() == before


def test_scan_works_on_read_only_directory(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "a.jpg", base_image())
    mode = photos_dir.stat().st_mode
    os.chmod(photos_dir, stat.S_IRUSR | stat.S_IXUSR)
    try:
        summary = scan_directory(photos_dir, fake_store)
    finally:
        os.chmod(photos_dir, mode)
    assert summary.processed == 1 and summary.errors == 0


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root czyta wszystko")
def test_unreadable_file_is_error_record(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "a.jpg", base_image())
    locked = make_jpeg(photos_dir / "locked.jpg", base_image(seed=8))
    os.chmod(locked, 0)
    try:
        summary = scan_directory(photos_dir, fake_store)
    finally:
        os.chmod(locked, 0o644)

    recs = _by_name(fake_store)
    assert recs["locked.jpg"].status == ProcessingStatus.ERROR
    assert recs["a.jpg"].status == ProcessingStatus.SCANNED
    assert summary.errors == 1


def test_records_have_timezone_aware_mtime(photos_dir, make_jpeg, fake_store):
    make_jpeg(photos_dir / "a.jpg", base_image())
    scan_directory(photos_dir, fake_store)
    rec = next(iter(fake_store.records.values()))
    assert rec.mtime.tzinfo is not None
    assert rec.size_bytes == (photos_dir / "a.jpg").stat().st_size
