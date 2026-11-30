"""Grupy sha256, pary pHash, kandydaci jakościowi (bez bazy)."""

from __future__ import annotations

from pathlib import Path

import pytest
from photo_core import PhotoRecord, ProcessingStatus
from photo_quarantine.analysis import (
    REASON_ANIMATED,
    REASON_BLURRED,
    REASON_UNIFORM,
    Thresholds,
    analyze,
    phash_pairs,
    quality_flags,
    sha256_groups,
)


def fname(record: PhotoRecord) -> str:
    return Path(record.path).name


H0 = "0000000000000000"
H10 = "00000000000003ff"  # 10 bitów różnicy względem H0
H11 = "00000000000007ff"  # 11 bitów różnicy względem H0


def test_sha_groups_only_for_repeated_hashes(make_file, make_record):
    a = make_record(make_file("a.jpg", b"same"), b"same", mtime_offset_days=2)
    b = make_record(make_file("b.jpg", b"same"), b"same", mtime_offset_days=1)
    single = make_record(make_file("c.jpg", b"other"), b"other")
    no_sha = make_record("/x/none.jpg", sha256=None)

    groups = sha256_groups([a, b, single, no_sha])

    assert len(groups) == 1
    assert [str(r.path) for r in groups[0]] == [str(b.path), str(a.path)]


def test_canonical_is_oldest_then_shortest_path(make_file, make_record):
    long_old = make_record(make_file("dluga_nazwa/z.jpg", b"x"), b"x", mtime_offset_days=0)
    short_new = make_record(make_file("k.jpg", b"x"), b"x", mtime_offset_days=5)
    short_old = make_record(make_file("kk.jpg", b"x"), b"x", mtime_offset_days=0)

    (group,) = sha256_groups([long_old, short_new, short_old])

    # Najstarszy mtime wygrywa (dwa rekordy z 0 dniem); przy remisie krótsza ścieżka: kk.jpg.
    assert fname(group[0]) == "kk.jpg"
    assert [fname(r) for r in group] == ["kk.jpg", "z.jpg", "k.jpg"]


def test_phash_threshold_is_inclusive(make_file, make_record):
    near = make_record(make_file("near.jpg", b"1"), b"1", phash=H10)
    far = make_record(make_file("far.jpg", b"2"), b"2", phash=H11)
    base = make_record(make_file("base.jpg", b"3"), b"3", phash=H0)

    pairs = phash_pairs([near, far, base], max_distance=10)

    found = {(fname(p.left), fname(p.right), p.distance) for p in pairs}
    # base-near: 10 bitów (w progu); base-far: 11 bitów (poza progiem); near-far: 1 bit.
    assert found == {("base.jpg", "near.jpg", 10), ("far.jpg", "near.jpg", 1)}


def test_phash_pairs_exclude_identical_sha256(make_file, make_record):
    a = make_record(make_file("a.jpg", b"same"), b"same", phash=H0)
    a_copy = make_record(make_file("a_copy.jpg", b"same"), b"same", phash=H0)
    other = make_record(make_file("other.jpg", b"diff"), b"diff", phash=H10)

    pairs = phash_pairs([a, a_copy, other], max_distance=10)

    keys = {frozenset((fname(p.left), fname(p.right))) for p in pairs}
    assert frozenset(("a.jpg", "a_copy.jpg")) not in keys
    assert keys == {frozenset(("a.jpg", "other.jpg")), frozenset(("a_copy.jpg", "other.jpg"))}


def test_phash_pairs_skip_records_without_phash(make_file, make_record):
    with_hash = make_record(make_file("a.jpg", b"1"), b"1", phash=H0)
    without = make_record(make_file("b.jpg", b"2"), b"2", phash=None)

    assert phash_pairs([with_hash, without], max_distance=10) == []


def test_phash_threshold_out_of_range_rejected():
    with pytest.raises(ValueError):
        phash_pairs([], max_distance=65)
    with pytest.raises(ValueError):
        Thresholds(phash_max_distance=-1)


def test_quality_flags_respect_thresholds(make_file, make_record):
    gif = make_record(make_file("a.gif", b"g"), b"g", is_animated=True, contrast=50, sharpness=200)
    flat = make_record(make_file("b.jpg", b"f"), b"f", contrast=2.0, sharpness=200)
    blurred = make_record(make_file("c.jpg", b"b"), b"b", contrast=50, sharpness=5.0)
    unknown = make_record(make_file("d.jpg", b"u"), b"u", contrast=None, sharpness=None)

    flags = quality_flags(
        [gif, flat, blurred, unknown], Thresholds(min_contrast=10, min_sharpness=50)
    )

    got = {(f.reason, fname(f.record)) for f in flags}
    assert got == {
        (REASON_ANIMATED, "a.gif"),
        (REASON_UNIFORM, "b.jpg"),
        (REASON_BLURRED, "c.jpg"),
    }


def test_analyze_bundles_results(make_file, make_record):
    a = make_record(make_file("a.jpg", b"same"), b"same", phash=H0)
    b = make_record(make_file("b.jpg", b"same"), b"same", phash=H0)
    result = analyze([a, b], Thresholds())
    assert len(result.sha_groups) == 1
    assert result.pairs == []
    assert result.flags == []
    assert ProcessingStatus.SCANNED == a.status
