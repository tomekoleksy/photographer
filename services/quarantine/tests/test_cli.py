"""Komendy CLI na katalogu tymczasowym. Rekordy podajemy zamiast bazy (monkeypatch)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

import pytest
from photo_quarantine import cli
from photo_quarantine.analysis import Thresholds
from photo_quarantine.config import load_thresholds


def snapshot(root: Path) -> dict[str, str]:
    """Mapa: ścieżka względna -> sha256 treści; katalogi jako wpisy "DIR"."""
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        if path.is_dir():
            result[rel] = "DIR"
        else:
            result[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


@pytest.fixture
def library(make_file, make_record, monkeypatch):
    """Biblioteka: dwie kopie (duplikat), jeden GIF, jeden plik bez hashy poza grupami."""
    keep = make_file("lib/keep.jpg", b"same bytes")
    dup = make_file("lib/nested/dup.jpg", b"same bytes")
    gif = make_file("lib/anim.gif", b"gif bytes")
    records = [
        make_record(keep, b"same bytes", mtime_offset_days=0),
        make_record(dup, b"same bytes", mtime_offset_days=5),
        make_record(gif, b"gif bytes", is_animated=True),
    ]
    monkeypatch.setattr(cli, "_load_records", lambda: records)
    monkeypatch.setattr(cli, "_load_report_inputs", lambda review_model, neighbors: (records, None))
    return {"root": keep.parents[1], "keep": keep, "dup": dup, "gif": gif}


def test_dry_run_changes_nothing(library, tmp_path, capsys):
    root = library["root"]
    target = tmp_path / "review"
    before = snapshot(root)

    code = cli.main(["move", "--target", str(target)])

    out = capsys.readouterr().out
    assert code == 0
    assert "dry-run" in out
    assert "duplicate_sha256" in out
    assert "animated" in out
    assert snapshot(root) == before
    assert not target.exists()


def test_dry_run_without_target_still_plans(library, capsys):
    before = snapshot(library["root"])
    assert cli.main(["move"]) == 0
    assert "Brak --target" in capsys.readouterr().out
    assert snapshot(library["root"]) == before


def test_apply_without_target_is_rejected(library, capsys):
    before = snapshot(library["root"])
    assert cli.main(["move", "--apply"]) == 2
    assert "wymaga --target" in capsys.readouterr().err
    assert snapshot(library["root"]) == before


def test_apply_moves_then_undo_restores(library, tmp_path):
    root = library["root"]
    original = snapshot(root)
    target = tmp_path / "review"

    assert cli.main(["move", "--target", str(target), "--apply"]) == 0

    log = target / "operations.jsonl"
    assert log.exists()
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert {e["reason"] for e in entries} == {"duplicate_sha256", "animated"}
    assert not library["dup"].exists()
    assert not library["gif"].exists()
    assert library["keep"].exists()  # kanoniczny zostaje
    assert (target / "duplicate_sha256" / "dup.jpg").exists()
    assert (target / "animated" / "anim.gif").exists()

    # Cofanie bez --apply tylko pokazuje plan.
    assert cli.main(["undo", "--log", str(log)]) == 0
    assert not library["dup"].exists()

    assert cli.main(["undo", "--log", str(log), "--apply"]) == 0
    assert snapshot(root) == original


def test_apply_name_collision_gets_suffix(make_file, make_record, monkeypatch, tmp_path):
    # Dwa różne rozmazane pliki o tej samej nazwie: blurred/IMG.jpg i blurred/IMG_1.jpg.
    first = make_file("a/IMG.jpg", b"blur one")
    second = make_file("b/IMG.jpg", b"blur two")
    records = [
        make_record(first, b"blur one", sharpness=1.0),
        make_record(second, b"blur two", sharpness=1.0),
    ]
    monkeypatch.setattr(cli, "_load_records", lambda: records)
    target = tmp_path / "review"

    assert cli.main(["move", "--target", str(target), "--apply"]) == 0

    blurred = target / "blurred"
    assert sorted(p.name for p in blurred.iterdir()) == ["IMG.jpg", "IMG_1.jpg"]
    assert not first.exists()
    assert not second.exists()


def test_apply_skips_file_with_changed_hash(make_file, make_record, monkeypatch, tmp_path, capsys):
    target = tmp_path / "review"
    path = make_file("c.gif", b"after scan")
    record = make_record(path, b"before scan", is_animated=True)
    monkeypatch.setattr(cli, "_load_records", lambda: [record])

    assert cli.main(["move", "--target", str(target), "--apply"]) == 0

    assert path.exists()
    assert "sha256 nie zgadza się" in capsys.readouterr().err


@pytest.mark.parametrize("fmt", ["json", "csv"])
def test_report_formats_do_not_touch_disk(library, tmp_path, fmt, capsys):
    before = snapshot(library["root"])
    out_file = tmp_path / "out" / f"report.{fmt}"

    assert cli.main(["report", "--format", fmt, "--output", str(out_file)]) == 0

    assert snapshot(library["root"]) == before
    text = out_file.read_text(encoding="utf-8")
    if fmt == "json":
        data = json.loads(text)
        assert len(data["duplicates_sha256"]) == 1
        assert data["candidates"]["animated"][0]["path"].endswith("anim.gif")
    else:
        rows = list(csv.DictReader(io.StringIO(text)))
        kinds = {row["kind"] for row in rows}
        assert {"duplicate_sha256", "candidate"} <= kinds


def test_report_console_on_stdout(library, capsys):
    assert cli.main(["report"]) == 0
    out = capsys.readouterr().out
    assert "Grupy identycznych plików" in out
    assert "nic nie zmieniono" in out


def test_thresholds_env_and_cli_precedence():
    env = {
        "QUARANTINE_PHASH_MAX_DISTANCE": "6",
        "QUARANTINE_MIN_CONTRAST": "12.5",
        "QUARANTINE_MIN_SHARPNESS": "30",
    }
    assert load_thresholds({}) == Thresholds()
    from_env = load_thresholds(env)
    assert from_env == Thresholds(phash_max_distance=6, min_contrast=12.5, min_sharpness=30.0)

    from photo_quarantine.config import ThresholdOverrides

    merged = load_thresholds(env, ThresholdOverrides(phash_max_distance=8))
    assert merged.phash_max_distance == 8
    assert merged.min_contrast == 12.5


def test_bad_env_value_is_reported(capsys, monkeypatch):
    monkeypatch.setenv("QUARANTINE_PHASH_MAX_DISTANCE", "dużo")
    monkeypatch.setattr(cli, "_load_records", lambda: [])
    assert cli.main(["report"]) == 2
    assert "QUARANTINE_PHASH_MAX_DISTANCE" in capsys.readouterr().err
