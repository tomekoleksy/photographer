"""Operacje na plikach: weryfikacja źródła, przenoszenie bez kasowania, log JSONL i cofanie.

Zasady:
- Nigdy nie kasuje plików. Przeniesienie to `os.rename` w obrębie jednego systemu plików;
  przy innym wolumenie (EXDEV) plik jest pomijany z błędem.
- Przed każdym przeniesieniem: plik istnieje i jego sha256 zgadza się z bazą.
- Nie nadpisuje: kolizje nazw dostają sufiks `_1`, `_2`, a przy cofaniu kolizja pomija plik.
- Wpis w logu jest zapisywany po przeniesieniu; jeśli zapis się nie uda, plik wraca na miejsce.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HASH_CHUNK_BYTES = 1024 * 1024
DEFAULT_LOG_NAME = "operations.jsonl"

OP_MOVE = "move"
OP_UNDO = "undo"


def file_sha256(path: Path) -> str:
    """SHA-256 liczony strumieniowo."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class MoveRequest:
    """Żądanie przeniesienia pliku ze zdjęć do kwarantanny (przed sprawdzeniem)."""

    src: Path
    reason: str
    sha256: str | None


@dataclass(frozen=True)
class Transfer:
    """Zaplanowane przeniesienie `src -> dst`. `problem` ustawione oznacza pominięcie."""

    src: Path
    dst: Path | None
    reason: str
    sha256: str | None
    problem: str | None = None

    @property
    def ready(self) -> bool:
        return self.problem is None and self.dst is not None


@dataclass(frozen=True)
class Outcome:
    transfer: Transfer
    status: str  # "moved" | "skipped" | "error"
    message: str = ""


def unique_destination(directory: Path, name: str, reserved: set[str]) -> Path:
    """Pierwsza wolna ścieżka `directory/name`, potem `stem_1.ext`, `stem_2.ext`, ...

    Sprawdza dysk i rezerwacje z tego przebiegu, żeby dwa pliki nie trafiły w to samo miejsce.
    """
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate = directory / name
    counter = 1
    while os.path.lexists(candidate) or str(candidate) in reserved:
        candidate = directory / f"{stem}_{counter}{suffix}"
        counter += 1
    reserved.add(str(candidate))
    return candidate


def check_source(src: Path, expected_sha256: str | None) -> str | None:
    """Zwraca powód pominięcia albo `None`, gdy plik można przenieść."""
    if expected_sha256 is None:
        return "brak sha256 w bazie"
    if not src.is_file():
        return "plik nie istnieje"
    try:
        actual = file_sha256(src)
    except OSError as exc:
        return f"nie można odczytać pliku: {exc}"
    if actual != expected_sha256:
        return "sha256 nie zgadza się z bazą (plik zmieniony po skanie)"
    return None


def plan_moves(requests: Sequence[MoveRequest], target: Path | None) -> list[Transfer]:
    """Planuje przeniesienia: sprawdza źródła i wylicza cele `target/<reason>/<nazwa>`.

    Bez `target` (tryb podglądu) cele są `None`, a źródła i tak są weryfikowane.
    Odczytuje tylko dysk.
    """
    reserved: set[str] = set()
    transfers: list[Transfer] = []
    for request in requests:
        problem = check_source(request.src, request.sha256)
        dst: Path | None = None
        if problem is None and target is not None:
            dst = unique_destination(target / request.reason, request.src.name, reserved)
        transfers.append(
            Transfer(
                src=request.src,
                dst=dst,
                reason=request.reason,
                sha256=request.sha256,
                problem=problem,
            )
        )
    return transfers


def append_log(log_path: Path, entry: dict[str, Any]) -> None:
    """Dopisuje jedną linię JSON i wymusza zapis na dysk."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def execute_transfers(transfers: Iterable[Transfer], log_path: Path, op: str) -> list[Outcome]:
    """Wykonuje gotowe przeniesienia i zapisuje wpis do logu po każdym sukcesie.

    `op` to `move` (src = oryginał, dst = kwarantanna) albo `undo` (odwrotnie).
    Jeśli zapis logu się nie uda, plik jest cofany, a przetwarzanie się zatrzymuje.
    """
    outcomes: list[Outcome] = []
    for transfer in transfers:
        if transfer.problem is not None:
            outcomes.append(Outcome(transfer, "skipped", transfer.problem))
            continue
        if transfer.dst is None:
            outcomes.append(Outcome(transfer, "skipped", "brak katalogu docelowego"))
            continue
        if os.path.lexists(transfer.dst):
            outcomes.append(Outcome(transfer, "skipped", "miejsce docelowe zajęte (kolizja)"))
            continue
        try:
            transfer.dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(transfer.src, transfer.dst)
        except OSError as exc:
            outcomes.append(Outcome(transfer, "error", f"przeniesienie nieudane: {exc}"))
            continue

        entry = {
            "ts": _now(),
            "op": op,
            "src": str(transfer.src),
            "dst": str(transfer.dst),
            "reason": transfer.reason,
            "sha256": transfer.sha256,
        }
        try:
            append_log(log_path, entry)
        except OSError as exc:
            try:
                os.rename(transfer.dst, transfer.src)
                note = "plik cofnięto na miejsce"
            except OSError:
                note = f"UWAGA: nie udało się cofnąć pliku, jest w {transfer.dst}"
            outcomes.append(Outcome(transfer, "error", f"nie zapisano logu ({exc}); {note}"))
            break
        outcomes.append(Outcome(transfer, "moved", ""))
    return outcomes


def read_log(log_path: Path) -> list[dict[str, Any]]:
    """Czyta wpisy JSONL. Błędna linia zgłasza numer linii."""
    entries: list[dict[str, Any]] = []
    with log_path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{log_path}:{number}: niepoprawna linia JSON") from exc
    return entries


def active_moves(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Przeniesienia, które nie zostały cofnięte.

    Kluczem jest ścieżka w kwarantannie: `undo` z tym `src` zdejmuje wpis `move`.
    """
    active: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry.get("op") == OP_MOVE:
            active[entry["dst"]] = entry
        elif entry.get("op") == OP_UNDO:
            active.pop(entry.get("src", ""), None)
    return list(active.values())


def plan_undo(entries: Iterable[dict[str, Any]]) -> list[Transfer]:
    """Plan cofnięcia: kwarantanna -> oryginał. Pomija brakujące, kolidujące i zmienione pliki."""
    transfers: list[Transfer] = []
    for entry in active_moves(entries):
        quarantined = Path(entry["dst"])
        original = Path(entry["src"])
        sha = entry.get("sha256")
        problem: str | None = None
        if not quarantined.is_file():
            problem = "brak pliku w kwarantannie"
        elif os.path.lexists(original):
            problem = "oryginalne miejsce zajęte (kolizja), nie nadpisuję"
        elif sha is None or file_sha256(quarantined) != sha:
            problem = "sha256 nie zgadza się z logiem (plik zmieniony)"
        transfers.append(
            Transfer(
                src=quarantined,
                dst=original,
                reason=str(entry.get("reason", "")),
                sha256=sha,
                problem=problem,
            )
        )
    return transfers
