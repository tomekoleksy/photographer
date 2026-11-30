"""Wybór plików do przeniesienia (bez dotykania dysku).

Reguły (w tej kolejności, każdy plik dostaje co najwyżej jeden powód):
1. `duplicate_sha256`: w grupie identycznych plików zostaje kanoniczny (najstarszy mtime,
   potem najkrótsza ścieżka, potem leksykalnie); pozostałe są przenoszone.
2. `near_duplicate_phash`: spośród plików, które nie zostały przeniesione w kroku 1, łączymy
   pary o odległości pHash <= próg w składowe (łańcuchy też). W każdej składowej zostaje
   kanoniczny, reszta jest przenoszona.
3. Kandydaci jakościowi (`animated`, `uniform`, `blurred`): tylko pliki, które nie należą
   do żadnej grupy duplikatów. Kanoniczne kopie nigdy nie trafiają tu z powodu jakości,
   więc każda grupa zawsze zostawia jeden plik na miejscu.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from photo_core import PhotoRecord

from photo_quarantine.analysis import (
    REASON_DUPLICATE_SHA256,
    REASON_NEAR_DUPLICATE,
    Analysis,
    canonical_key,
    record_key,
)
from photo_quarantine.fileops import MoveRequest


def _components(keys: Iterable[str], edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Składowe grafu (union-find). Zwraca tylko listy z >= 2 elementami."""
    parent: dict[str, str] = {key: key for key in keys}

    def find(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for left, right in edges:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    members: dict[str, list[str]] = {}
    for key in parent:
        members.setdefault(find(key), []).append(key)
    return [sorted(group) for group in members.values() if len(group) > 1]


def build_move_requests(analysis: Analysis) -> list[MoveRequest]:
    """Lista plików do przeniesienia z powodem, według reguł z docstringa modułu."""
    by_key: dict[str, PhotoRecord] = {record_key(r): r for r in analysis.records}
    requests: list[MoveRequest] = []
    moved: set[str] = set()
    grouped: set[str] = set()

    def request(record: PhotoRecord, reason: str) -> None:
        requests.append(MoveRequest(src=Path(record.path), reason=reason, sha256=record.sha256))
        moved.add(record_key(record))

    # 1. Duplikaty sha256.
    for group in analysis.sha_groups:
        grouped.update(record_key(r) for r in group)
        for record in group[1:]:
            request(record, REASON_DUPLICATE_SHA256)

    # 2. Bliskie kopie pHash wśród plików, które zostały na miejscu.
    alive = set(by_key) - moved
    edges = [
        (record_key(p.left), record_key(p.right))
        for p in analysis.pairs
        if record_key(p.left) in alive and record_key(p.right) in alive
    ]
    for component in _components(alive, edges):
        grouped.update(component)
        members = sorted((by_key[key] for key in component), key=canonical_key)
        for record in members[1:]:
            request(record, REASON_NEAR_DUPLICATE)

    # 3. Kandydaci jakościowi spoza grup.
    reasons_by_key: dict[str, list[str]] = {}
    for flag in analysis.flags:
        reasons_by_key.setdefault(record_key(flag.record), []).append(flag.reason)
    priority = {reason: index for index, reason in enumerate(("animated", "uniform", "blurred"))}
    for record in analysis.records:
        key = record_key(record)
        if key in moved or key in grouped or key not in reasons_by_key:
            continue
        reason = min(reasons_by_key[key], key=lambda value: priority[value])
        request(record, reason)

    return requests
