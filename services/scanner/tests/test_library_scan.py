"""Skan biblioteki do modelu zasobów. Testy z bazą wymagają Dockera."""

from __future__ import annotations

import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import photo_scanner.library_scan as library_scan
import pytest
from helpers import base_image
from photo_core import (
    FileRole,
    ensure_library,
    list_active_assets,
    list_exact_duplicates,
    transaction,
)
from photo_scanner.asset_analysis import FileJob, analyze_file, jpeg_content_hash, thumb_path
from photo_scanner.library_scan import ScanAborted, list_files, scan_library
from PIL import Image

XMP = b"http://ns.adobe.com/xap/1.0/\0"


def _jpeg(path: Path, seed: int = 7, **kw) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    base_image(seed).save(path, "JPEG", quality=90, **kw)
    return path


def _with_segment(data: bytes, marker: int, body: bytes) -> bytes:
    return data[:2] + bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body + data[2:]


# --- hasz treści ----------------------------------------------------------------------------


def test_content_hash_ignores_only_tags(tmp_path: Path) -> None:
    data = _jpeg(tmp_path / "a.jpg").read_bytes()
    base = jpeg_content_hash(data)
    assert base is not None
    assert jpeg_content_hash(_with_segment(data, 0xE1, XMP + b"<x/>")) == base
    assert jpeg_content_hash(_with_segment(data, 0xED, b"Photoshop 3.0\0tagi")) == base
    assert jpeg_content_hash(_with_segment(data, 0xE1, b"Exif\0\0inna data")) != base
    assert jpeg_content_hash(data + b"x") != base


@pytest.mark.parametrize("bad", [b"", b"\xff\xd8", b"\xff\xd8\xff", b"GIF89a", b"\xff\xd8abcdef"])
def test_content_hash_of_broken_jpeg_is_none(bad: bytes) -> None:
    assert jpeg_content_hash(bad) is None


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="wymaga exiftool")
def test_content_hash_survives_real_exiftool_tagging(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x010F] = "FUJIFILM"
    path = _jpeg(tmp_path / "a.jpg", exif=exif.tobytes())
    before = path.read_bytes()
    for args in (["-XMP-dc:Subject=moje:gory"], ["-IPTC:Keywords=moje:gory"]):
        subprocess.run(["exiftool", "-q", "-overwrite_original", *args, str(path)], check=True)
    assert path.read_bytes() != before
    assert jpeg_content_hash(path.read_bytes()) == jpeg_content_hash(before)


# --- pojedynczy plik ------------------------------------------------------------------------


def _analyze(root: Path, name: str, role: FileRole = FileRole.JPEG):
    return analyze_file(FileJob(root=root, rel_path=name, role=role, thumb_dir=root / "thumbs"))


def test_analyze_creates_thumbnail(tmp_path: Path) -> None:
    _jpeg(tmp_path / "a.jpg")
    file = _analyze(tmp_path, "a.jpg")
    with Image.open(thumb_path(tmp_path / "thumbs", file.sha256)) as thumb:
        assert thumb.size == (512, 384)
    assert (file.width, file.height, file.error) == (640, 480, None)


def test_undecodable_file_keeps_hash(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"to nie jest zdjecie")
    file = _analyze(tmp_path, "a.jpg")
    assert file.sha256 and file.content_hash == file.sha256
    assert file.error and file.phash is None


def test_unreadable_file_returns_error(tmp_path: Path) -> None:
    assert isinstance(_analyze(tmp_path, "brak.jpg"), str)


def test_full_disk_is_not_blamed_on_the_photo(tmp_path: Path) -> None:
    _jpeg(tmp_path / "a.jpg")
    (tmp_path / "thumbs").write_text("plik zamiast katalogu")
    assert isinstance(_analyze(tmp_path, "a.jpg"), str)


def test_multi_image_jpeg_is_not_animated(tmp_path: Path) -> None:
    base_image(1).save(tmp_path / "p.jpg", "MPO", save_all=True, append_images=[base_image(2)])
    assert _analyze(tmp_path, "p.jpg").is_animated is False


# --- lista plików ---------------------------------------------------------------------------


def test_list_files_excludes_system_dirs_and_trash(tmp_path: Path) -> None:
    for name in (
        "ok/a.jpg",
        "ok/_kosz/b.jpg",
        "_kosz/c.jpg",
        "ok/@eaDir/d.jpg",
        "#recycle/e.jpg",
        ".ukryty/f.jpg",
        "ok/._a.jpg",
        "ok/x.txt",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "link.jpg").symlink_to(tmp_path / "ok/a.jpg")
    assert [p for p, *_ in list_files(tmp_path, "_kosz")] == ["ok/a.jpg", "ok/_kosz/b.jpg"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root czyta wszystko")
def test_unreadable_directory_aborts(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir(mode=0o000)
    try:
        with pytest.raises(ScanAborted):
            list(list_files(tmp_path, "_kosz"))
    finally:
        (tmp_path / "a").chmod(0o700)


# --- cały skan ------------------------------------------------------------------------------


@pytest.fixture
def scan(db, pg_url: str, photos_dir: Path, tmp_path: Path):
    def _scan(**kw):
        with ThreadPoolExecutor(2) as pool:
            return scan_library(
                photos_dir,
                "test",
                "_kosz",
                tmp_path / "cache",
                lambda: transaction(pg_url),
                **{"pool": pool, **kw},
            )

    return _scan


def _assets(db) -> dict[str, list[str]]:
    found = list_active_assets(db, ensure_library(db, "test"))
    return {a.group_key: [f.rel_path for f in a.files] for a in found}


@pytest.mark.docker
def test_scan_is_incremental_and_read_only(scan, db, photos_dir: Path, monkeypatch) -> None:
    _jpeg(photos_dir / "a/IMG_1.jpg")
    (photos_dir / "a/IMG_1.mov").write_bytes(b"film")
    _jpeg(photos_dir / "b/kopia.jpg")
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in photos_dir.rglob("*")}

    first = scan()
    assert (first.saved, first.unchanged, first.files) == (2, 0, 3)
    [group] = list_exact_duplicates(db, ensure_library(db, "test"))
    assert [a.group_key for a in group.complete] == ["a/img_1"]  # ma też MOV
    assert [a.group_key for a in group.partial] == ["b/kopia"]

    monkeypatch.setattr(library_scan, "analyze_file", lambda job: pytest.fail("ponowna analiza"))
    second = scan()
    assert (second.saved, second.unchanged) == (0, 2)
    assert {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in photos_dir.rglob("*")} == before


@pytest.mark.docker
def test_scan_with_real_process_pool(scan, photos_dir: Path) -> None:
    _jpeg(photos_dir / "a.jpg")
    assert scan(pool=None).saved == 1


@pytest.mark.docker
def test_changed_added_and_removed_files(scan, db, photos_dir: Path) -> None:
    a, b = _jpeg(photos_dir / "a.jpg", 1), _jpeg(photos_dir / "b.jpg", 1)
    scan()
    _jpeg(a, 2)
    b.unlink()
    (photos_dir / "a.aae").write_bytes(b"edycja")
    report = scan()
    assert (report.saved, report.missing) == (1, 1)
    assert _assets(db) == {"a": ["a.aae", "a.jpg"]}
    assert list_exact_duplicates(db, ensure_library(db, "test")) == []


@pytest.mark.docker
def test_regrouping_moves_file_to_new_asset(scan, db, photos_dir: Path) -> None:
    _jpeg(photos_dir / "i.jpg")
    scan()
    base_image(3).save(photos_dir / "i.png")
    scan()
    assert sorted(_assets(db).values()) == [["i.jpg"], ["i.png"]]
    assert scan().saved == 0


@pytest.mark.docker
def test_unplugged_library_does_not_mark_files_missing(scan, db, photos_dir: Path) -> None:
    _jpeg(photos_dir / "a.jpg")
    scan()
    photos_dir.rename(photos_dir.with_name("odlaczone"))
    with pytest.raises(ScanAborted):
        scan()
    photos_dir.mkdir()  # pusty punkt montowania
    with pytest.raises(ScanAborted):
        scan()
    assert _assets(db) == {"a": ["a.jpg"]}


@pytest.mark.docker
def test_group_with_unreadable_file_waits_for_next_scan(
    scan, db, photos_dir: Path, monkeypatch
) -> None:
    _jpeg(photos_dir / "a.jpg")
    (photos_dir / "a.mov").write_bytes(b"film")
    _jpeg(photos_dir / "b.jpg", 3)
    real = library_scan.analyze_file
    monkeypatch.setattr(
        library_scan,
        "analyze_file",
        lambda job: "PermissionError" if job.rel_path == "a.mov" else real(job),
    )
    assert scan().unreadable == 1
    assert list(_assets(db)) == ["b"]
    monkeypatch.undo()
    assert scan().saved == 1
    assert list(_assets(db)) == ["a", "b"]


@pytest.mark.docker
def test_interrupted_scan_resumes(scan, photos_dir: Path, monkeypatch) -> None:
    monkeypatch.setattr(library_scan, "BATCH_GROUPS", 1)
    for i in range(3):
        _jpeg(photos_dir / f"{i}.jpg", i)

    def stop(done: int, total: int) -> None:
        if done == 2:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        scan(on_progress=stop)
    report = scan()
    assert (report.unchanged, report.saved) == (2, 1)


@pytest.mark.docker
def test_file_restored_during_scan_is_not_missing(scan, db, photos_dir: Path, monkeypatch) -> None:
    """Lista plików powstaje na początku skanu. Plik mógł potem wrócić z kosza."""
    from photo_scanner import library_scan

    _jpeg(photos_dir / "a.jpg")
    _jpeg(photos_dir / "b.jpg", seed=8)
    scan()
    real = library_scan.list_files
    monkeypatch.setattr(
        library_scan, "list_files", lambda *a: [f for f in real(*a) if f[0] != "b.jpg"]
    )
    assert scan().missing == 0
