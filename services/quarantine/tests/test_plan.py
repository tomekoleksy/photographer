"""Reguły wyboru plików do przeniesienia (bez dysku poza fixture plików)."""

from __future__ import annotations

from pathlib import Path

from photo_quarantine.analysis import Thresholds, analyze
from photo_quarantine.fileops import MoveRequest
from photo_quarantine.plan import build_move_requests

H0 = "0000000000000000"
H5 = "000000000000001f"  # 5 bitów od H0
H10 = "00000000000003ff"  # 10 bitów od H0


def _by_name(requests: list[MoveRequest]) -> dict[str, str]:
    return {r.src.name: r.reason for r in requests}


def test_sha_duplicates_keep_oldest_and_move_others(make_file, make_record):
    keep = make_record(make_file("a/keep.jpg", b"s"), b"s", mtime_offset_days=0)
    dup = make_record(make_file("b/dup.jpg", b"s"), b"s", mtime_offset_days=3)
    requests = build_move_requests(analyze([dup, keep], Thresholds()))
    assert _by_name(requests) == {"dup.jpg": "duplicate_sha256"}


def test_near_duplicate_chain_keeps_one_per_component(make_file, make_record):
    # A-B 5 bitów, B-C 5 bitów, A-C 10 bitów: składowa {A,B,C}, zostaje najstarszy A.
    a = make_record(make_file("a.jpg", b"1"), b"1", phash=H0, mtime_offset_days=0)
    b = make_record(make_file("b.jpg", b"2"), b"2", phash=H5, mtime_offset_days=1)
    c = make_record(make_file("c.jpg", b"3"), b"3", phash=H10, mtime_offset_days=2)
    requests = build_move_requests(analyze([a, b, c], Thresholds(phash_max_distance=10)))
    assert _by_name(requests) == {"b.jpg": "near_duplicate_phash", "c.jpg": "near_duplicate_phash"}


def test_near_duplicate_on_sha_duplicate_is_not_double_counted(make_file, make_record):
    keep = make_record(make_file("keep.jpg", b"s"), b"s", phash=H0, mtime_offset_days=0)
    dup = make_record(make_file("dup.jpg", b"s"), b"s", phash=H0, mtime_offset_days=1)
    near = make_record(make_file("near.jpg", b"n"), b"n", phash=H5, mtime_offset_days=2)
    requests = build_move_requests(analyze([keep, dup, near], Thresholds()))
    assert _by_name(requests) == {"dup.jpg": "duplicate_sha256", "near.jpg": "near_duplicate_phash"}


def test_quality_candidates_skip_group_members(make_file, make_record):
    # Kanoniczna jednolita kopia zostaje; kopia idzie jako duplikat, nie jako jednolita.
    keep = make_record(make_file("keep.jpg", b"u"), b"u", contrast=1.0, mtime_offset_days=0)
    dup = make_record(make_file("dup.jpg", b"u"), b"u", contrast=1.0, mtime_offset_days=1)
    requests = build_move_requests(analyze([keep, dup], Thresholds(min_contrast=10)))
    assert _by_name(requests) == {"dup.jpg": "duplicate_sha256"}


def test_singleton_quality_uses_priority(make_file, make_record):
    rec = make_record(
        make_file("gif.gif", b"g"),
        b"g",
        is_animated=True,
        contrast=1.0,
        sharpness=1.0,
    )
    flat = make_record(make_file("flat.jpg", b"f"), b"f", contrast=1.0, sharpness=200.0)
    blurred = make_record(make_file("blur.jpg", b"b"), b"b", contrast=50.0, sharpness=1.0)
    requests = build_move_requests(analyze([rec, flat, blurred], Thresholds()))
    assert _by_name(requests) == {
        "gif.gif": "animated",
        "flat.jpg": "uniform",
        "blur.jpg": "blurred",
    }


def test_requests_carry_source_path_and_sha(make_file, make_record):
    rec = make_record(make_file("x.gif", b"g"), b"g", is_animated=True)
    (request,) = build_move_requests(analyze([rec], Thresholds()))
    assert request.src == Path(rec.path)
    assert request.sha256 == rec.sha256
