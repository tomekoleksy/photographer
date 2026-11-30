"""Przenoszenie, log JSONL, cofanie, kolizje i weryfikacja sha256 (bez bazy)."""

from __future__ import annotations

import json

from photo_quarantine import fileops
from photo_quarantine.fileops import (
    MoveRequest,
    execute_transfers,
    file_sha256,
    plan_moves,
    plan_undo,
    read_log,
)


def _sha(content: bytes) -> str:
    import hashlib

    return hashlib.sha256(content).hexdigest()


def test_plan_moves_suffixes_collisions_and_reserves_names(make_file, tmp_path):
    first = make_file("a/IMG.jpg", b"one")
    second = make_file("b/IMG.jpg", b"two")
    target = tmp_path / "review"
    (target / "duplicate_sha256").mkdir(parents=True)
    (target / "duplicate_sha256" / "IMG.jpg").write_bytes(b"already here")

    transfers = plan_moves(
        [
            MoveRequest(first, "duplicate_sha256", _sha(b"one")),
            MoveRequest(second, "duplicate_sha256", _sha(b"two")),
        ],
        target,
    )

    names = [t.dst.name for t in transfers]
    assert names == ["IMG_1.jpg", "IMG_2.jpg"]
    assert all(t.ready for t in transfers)


def test_plan_moves_skips_changed_or_missing_sources(make_file, tmp_path):
    changed = make_file("changed.jpg", b"new content")
    missing = tmp_path / "photos" / "gone.jpg"

    transfers = plan_moves(
        [
            MoveRequest(changed, "uniform", _sha(b"old content")),
            MoveRequest(missing, "uniform", _sha(b"x")),
            MoveRequest(changed, "uniform", None),
        ],
        tmp_path / "review",
    )

    assert [t.ready for t in transfers] == [False, False, False]
    assert "sha256 nie zgadza się" in transfers[0].problem
    assert "nie istnieje" in transfers[1].problem
    assert "brak sha256" in transfers[2].problem


def test_plan_without_target_has_no_destination(make_file):
    src = make_file("x.gif", b"g")
    (transfer,) = plan_moves([MoveRequest(src, "animated", _sha(b"g"))], None)
    assert transfer.dst is None
    assert transfer.problem is None
    assert src.exists()


def test_execute_moves_writes_log_and_undo_restores(make_file, tmp_path):
    content = b"duplicate bytes"
    src = make_file("day1/copy.jpg", content)
    target = tmp_path / "review"
    log = target / "operations.jsonl"

    transfers = plan_moves([MoveRequest(src, "duplicate_sha256", _sha(content))], target)
    outcomes = execute_transfers([t for t in transfers if t.ready], log, fileops.OP_MOVE)

    dst = target / "duplicate_sha256" / "copy.jpg"
    assert [o.status for o in outcomes] == ["moved"]
    assert not src.exists()
    assert dst.read_bytes() == content

    entries = read_log(log)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["op"] == "move"
    assert entry["src"] == str(src)
    assert entry["dst"] == str(dst)
    assert entry["reason"] == "duplicate_sha256"
    assert entry["sha256"] == _sha(content)
    assert "ts" in entry

    undo_transfers = plan_undo(entries)
    assert [t.ready for t in undo_transfers] == [True]
    undo_outcomes = execute_transfers(undo_transfers, log, fileops.OP_UNDO)
    assert [o.status for o in undo_outcomes] == ["moved"]
    assert src.read_bytes() == content
    assert not dst.exists()

    # Po cofnięciu nic nie jest aktywne: drugie cofnięcie nie ma nic do zrobienia.
    assert plan_undo(read_log(log)) == []


def test_undo_does_not_overwrite_occupied_original(make_file, tmp_path):
    content = b"moved"
    src = make_file("x.jpg", content)
    target = tmp_path / "review"
    log = target / "operations.jsonl"
    transfers = plan_moves([MoveRequest(src, "blurred", _sha(content))], target)
    execute_transfers([t for t in transfers if t.ready], log, fileops.OP_MOVE)

    src.write_bytes(b"someone created a new file here")
    (undo,) = plan_undo(read_log(log))

    assert undo.problem is not None
    assert "kolizja" in undo.problem
    outcomes = execute_transfers([undo], log, fileops.OP_UNDO)
    assert [o.status for o in outcomes] == ["skipped"]
    assert src.read_bytes() == b"someone created a new file here"
    assert (target / "blurred" / "x.jpg").read_bytes() == content


def test_undo_skips_missing_quarantine_file(make_file, tmp_path):
    content = b"gone"
    src = make_file("g.jpg", content)
    target = tmp_path / "review"
    log = target / "operations.jsonl"
    transfers = plan_moves([MoveRequest(src, "animated", _sha(content))], target)
    execute_transfers([t for t in transfers if t.ready], log, fileops.OP_MOVE)
    (target / "animated" / "g.jpg").unlink()

    (undo,) = plan_undo(read_log(log))
    assert undo.problem == "brak pliku w kwarantannie"


def test_log_failure_rolls_back_move(make_file, tmp_path, monkeypatch):
    content = b"rollback"
    src = make_file("r.jpg", content)
    target = tmp_path / "review"
    log = target / "operations.jsonl"
    transfers = plan_moves([MoveRequest(src, "uniform", _sha(content))], target)

    def broken(_path, _entry):
        raise OSError("disk full")

    monkeypatch.setattr(fileops, "append_log", broken)
    outcomes = execute_transfers([t for t in transfers if t.ready], log, fileops.OP_MOVE)

    assert outcomes[0].status == "error"
    assert "plik cofnięto" in outcomes[0].message
    assert src.read_bytes() == content
    assert not (target / "uniform" / "r.jpg").exists()


def test_log_lines_are_valid_json(make_file, tmp_path):
    src = make_file("j.jpg", b"j")
    target = tmp_path / "review"
    log = target / "operations.jsonl"
    transfers = plan_moves([MoveRequest(src, "uniform", _sha(b"j"))], target)
    execute_transfers([t for t in transfers if t.ready], log, fileops.OP_MOVE)
    for line in log.read_text(encoding="utf-8").splitlines():
        json.loads(line)


def test_file_sha256_matches_hashlib(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"abc" * 500_000)
    assert file_sha256(path) == _sha(b"abc" * 500_000)
