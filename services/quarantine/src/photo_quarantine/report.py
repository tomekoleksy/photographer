"""Renderowanie raportu: konsola (po polsku), JSON i CSV. Funkcje są czyste (zwracają tekst)."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from photo_core import PhotoRecord

from photo_quarantine.analysis import QUALITY_REASONS, Analysis, record_key
from photo_quarantine.review import (
    NeighborHint,
    ReviewItem,
    ReviewSection,
    format_hint,
)

CSV_COLUMNS = [
    "kind",
    "reason",
    "sha256",
    "path",
    "related_path",
    "hamming_distance",
    "canonical",
    "size_bytes",
    "is_animated",
    "contrast",
    "sharpness",
    # Kolumny sekcji „do przejrzenia” dopisane na końcu (stare kolumny bez zmian).
    "category",
    "confidence",
    "confidence_reason",
    "neighbor_hint",
]

REVIEW_SKIPPED_TEXT = "pominięto (brak modelu: podaj --review-model albo QUARANTINE_REVIEW_MODEL)"


def _canonical_keys(analysis: Analysis) -> set[str]:
    return {record_key(group[0]) for group in analysis.sha_groups}


def _record_fields(record: PhotoRecord) -> dict[str, Any]:
    return {
        "path": str(record.path),
        "size_bytes": record.size_bytes,
        "is_animated": record.is_animated,
        "contrast": record.contrast,
        "sharpness": record.sharpness,
    }


def _review_fields(item: ReviewItem) -> dict[str, Any]:
    analysis = item.analysis
    return {
        "path": str(item.record.path),
        "sha256": item.record.sha256,
        "category": str(analysis.category),
        "confidence": analysis.confidence,
        "confidence_reason": analysis.confidence_reason,
    }


def _hint_to_dict(hint: NeighborHint) -> dict[str, Any]:
    without = hint.without_category
    return {
        "has_embedding": hint.has_embedding,
        "text": format_hint(hint),
        "categories": [
            {"category": v.category, "count": v.count, "max_cosine": v.max_cosine}
            for v in hint.categories
        ],
        "without_category": (
            None if without is None else {"count": without.count, "max_cosine": without.max_cosine}
        ),
    }


def _review_to_dict(review: ReviewSection | None) -> dict[str, Any]:
    if review is None:
        return {"model": None, "neighbors_k": None, "embedding_model": None, "items": []}
    return {
        "model": review.model,
        "neighbors_k": review.neighbors_k,
        "embedding_model": review.embedding_model,
        "items": [
            {**_review_fields(item), "neighbor_hint": _hint_to_dict(item.hint)}
            for item in review.items
        ],
    }


def to_dict(analysis: Analysis, review: ReviewSection | None = None) -> dict[str, Any]:
    canonical = _canonical_keys(analysis)
    thresholds = analysis.thresholds
    return {
        "thresholds": {
            "phash_max_distance": thresholds.phash_max_distance,
            "min_contrast": thresholds.min_contrast,
            "min_sharpness": thresholds.min_sharpness,
        },
        "duplicates_sha256": [
            {
                "sha256": group[0].sha256,
                "size_bytes": group[0].size_bytes,
                "members": [
                    {
                        "path": str(record.path),
                        "canonical": record_key(record) in canonical,
                        "mtime": record.mtime.isoformat(),
                    }
                    for record in group
                ],
            }
            for group in analysis.sha_groups
        ],
        "near_duplicates_phash": [
            {
                "left_path": str(pair.left.path),
                "right_path": str(pair.right.path),
                "hamming_distance": pair.distance,
            }
            for pair in analysis.pairs
        ],
        "candidates": {
            reason: [
                {**_record_fields(flag.record), "sha256": flag.record.sha256}
                for flag in analysis.flags
                if flag.reason == reason
            ]
            for reason in QUALITY_REASONS
        },
        "review": _review_to_dict(review),
    }


def to_json(analysis: Analysis, review: ReviewSection | None = None) -> str:
    return json.dumps(to_dict(analysis, review), ensure_ascii=False, indent=2) + "\n"


def to_csv(analysis: Analysis, review: ReviewSection | None = None) -> str:
    """Jeden wiersz na zdarzenie: element grupy sha256, para pHash, kandydat jakościowy
    albo zdjęcie do przeglądu (`kind=review`)."""
    canonical = _canonical_keys(analysis)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for group in analysis.sha_groups:
        for record in group:
            writer.writerow(
                {
                    "kind": "duplicate_sha256",
                    "reason": "duplicate_sha256",
                    "sha256": record.sha256,
                    "path": str(record.path),
                    "related_path": str(group[0].path),
                    "hamming_distance": "",
                    "canonical": record_key(record) in canonical,
                    "size_bytes": record.size_bytes,
                    "is_animated": record.is_animated,
                    "contrast": record.contrast,
                    "sharpness": record.sharpness,
                }
            )
    for pair in analysis.pairs:
        writer.writerow(
            {
                "kind": "near_duplicate_pair",
                "reason": "near_duplicate_phash",
                "sha256": pair.left.sha256,
                "path": str(pair.left.path),
                "related_path": str(pair.right.path),
                "hamming_distance": pair.distance,
                "canonical": "",
                "size_bytes": pair.left.size_bytes,
                "is_animated": pair.left.is_animated,
                "contrast": pair.left.contrast,
                "sharpness": pair.left.sharpness,
            }
        )
    for flag in analysis.flags:
        writer.writerow(
            {
                "kind": "candidate",
                "reason": flag.reason,
                "sha256": flag.record.sha256,
                "path": str(flag.record.path),
                "related_path": "",
                "hamming_distance": "",
                "canonical": "",
                "size_bytes": flag.record.size_bytes,
                "is_animated": flag.record.is_animated,
                "contrast": flag.record.contrast,
                "sharpness": flag.record.sharpness,
            }
        )
    review_items = review.items if review is not None else []
    for item in review_items:
        fields = _review_fields(item)
        writer.writerow(
            {
                "kind": "review",
                "reason": "keep_hint_review",
                "sha256": fields["sha256"],
                "path": fields["path"],
                "related_path": "",
                "hamming_distance": "",
                "canonical": "",
                "size_bytes": item.record.size_bytes,
                "is_animated": item.record.is_animated,
                "contrast": item.record.contrast,
                "sharpness": item.record.sharpness,
                "category": fields["category"],
                "confidence": fields["confidence"],
                "confidence_reason": fields["confidence_reason"] or "",
                "neighbor_hint": format_hint(item.hint),
            }
        )
    return buffer.getvalue()


def _console_review(review: ReviewSection | None) -> list[str]:
    if review is None or review.model is None:
        return [f"== Do przejrzenia: {REVIEW_SKIPPED_TEXT} =="]
    lines = [
        f"== Do przejrzenia (model {review.model}, sąsiedzi k={review.neighbors_k}, "
        f"embeddingi {review.embedding_model}): {len(review.items)} =="
    ]
    for item in review.items:
        analysis = item.analysis
        reason = analysis.confidence_reason or "brak uzasadnienia"
        lines.append(f"  {item.record.path}")
        lines.append(
            f"      sha256 {item.record.sha256} | kategoria {analysis.category} | "
            f"pewność {analysis.confidence:.2f} | {reason}"
        )
        lines.append(f"      podpowiedź sąsiadów: {format_hint(item.hint)}")
    if not review.items:
        lines.append("  brak zdjęć do przeglądu")
    return lines


def to_console(analysis: Analysis, review: ReviewSection | None = None) -> str:
    canonical = _canonical_keys(analysis)
    lines: list[str] = []
    t = analysis.thresholds
    lines.append("Raport kwarantanny (tylko odczyt, nic nie zmieniono)")
    lines.append(
        f"Progi: pHash <= {t.phash_max_distance}, kontrast < {t.min_contrast:g}, "
        f"ostrość < {t.min_sharpness:g}"
    )
    lines.append(f"Przeanalizowane rekordy: {len(analysis.records)}")
    lines.append("")

    lines.append(f"== Grupy identycznych plików (sha256): {len(analysis.sha_groups)} ==")
    for group in analysis.sha_groups:
        lines.append(f"sha256 {group[0].sha256} ({len(group)} plików, {group[0].size_bytes} B)")
        for record in group:
            mark = "kanoniczny" if record_key(record) in canonical else "kopia"
            lines.append(f"  [{mark}] {record.path}")
    lines.append("")

    lines.append(f"== Bliskie kopie (pHash): {len(analysis.pairs)} par ==")
    for pair in analysis.pairs:
        lines.append(f"  d={pair.distance:2d}  {pair.left.path}  <->  {pair.right.path}")
    lines.append("")

    for reason in QUALITY_REASONS:
        items = [flag.record for flag in analysis.flags if flag.reason == reason]
        lines.append(f"== Kandydaci: {reason} ({len(items)}) ==")
        for record in items:
            lines.append(
                f"  kontrast={_fmt(record.contrast)} ostrość={_fmt(record.sharpness)}  "
                f"{record.path}"
            )
        lines.append("")

    lines.extend(_console_review(review))
    lines.append("")

    lines.append(
        "Kandydaci jakościowi w grupach duplikatów nie są przenoszeni; patrz `move --help`."
    )
    return "\n".join(lines) + "\n"


def _fmt(value: float | None) -> str:
    return "brak" if value is None else f"{value:.1f}"
