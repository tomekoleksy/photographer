"""Sekcja „do przejrzenia”: zdjęcia z `keep_hint = review` i podpowiedź od sąsiadów z embeddingów.

Podpowiedź jest TYLKO w raporcie. Moduł nic nie zapisuje do bazy ani nie przenosi plików.

Część czysta (`summarize_neighbors`, `format_hint`, `rank_distinct_neighbors`) nie potrzebuje
bazy. Część z bazą (`build_review`) czyta przez API `photo_core` i `photo_embeddings`
(`load_vectors` raz na cały przebieg).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from photo_core import KeepHint, PhotoAnalysis, PhotoRecord, list_analyses_for_photos
from photo_embeddings.search import ModelVectors, PhotoRef, load_vectors
from photo_embeddings.similarity import normalize_rows
from sqlalchemy import ARRAY, BigInteger, Connection, bindparam, text

if TYPE_CHECKING:
    import numpy as np

DEFAULT_NEIGHBORS = 5
NO_CATEGORY_LABEL = "bez kategorii"
NO_EMBEDDING_TEXT = "brak embeddingu, brak podpowiedzi"
NO_NEIGHBORS_TEXT = "brak sąsiadów z embeddingiem"


@dataclass(frozen=True)
class CategoryVote:
    """Ile sąsiadów ma daną kategorię i jakie jest ich największe podobieństwo kosinusowe."""

    category: str | None  # None oznacza sąsiadów bez analizy („bez kategorii”)
    count: int
    max_cosine: float


@dataclass(frozen=True)
class NeighborHint:
    has_embedding: bool
    categories: list[CategoryVote] = field(default_factory=list)  # z analizą, posortowane
    without_category: CategoryVote | None = None  # sąsiedzi bez analizy


NO_EMBEDDING_HINT = NeighborHint(has_embedding=False)


@dataclass(frozen=True)
class ReviewItem:
    record: PhotoRecord
    analysis: PhotoAnalysis
    hint: NeighborHint


@dataclass(frozen=True)
class ReviewSection:
    """`model` = None oznacza, że sekcji nie policzono (brak modelu do przeglądu)."""

    model: str | None
    neighbors_k: int
    embedding_model: str | None
    items: list[ReviewItem] = field(default_factory=list)


def summarize_neighbors(votes: Iterable[tuple[float, str | None]]) -> NeighborHint:
    """Zlicza sąsiadów po kategorii. `votes`: pary (podobieństwo cos, kategoria albo None)."""
    counts: dict[str, int] = defaultdict(int)
    best: dict[str, float] = {}
    no_cat_count = 0
    no_cat_best: float | None = None
    for score, category in votes:
        if category is None:
            no_cat_count += 1
            no_cat_best = score if no_cat_best is None else max(no_cat_best, score)
            continue
        counts[category] += 1
        best[category] = score if category not in best else max(best[category], score)

    categories = [
        CategoryVote(category=name, count=counts[name], max_cosine=best[name]) for name in counts
    ]
    categories.sort(key=lambda v: (-v.count, -v.max_cosine, v.category or ""))
    without = (
        CategoryVote(category=None, count=no_cat_count, max_cosine=no_cat_best or 0.0)
        if no_cat_count
        else None
    )
    return NeighborHint(has_embedding=True, categories=categories, without_category=without)


def format_hint(hint: NeighborHint) -> str:
    """Tekst do konsoli i CSV, np. „receipt ×3 (cos 0.91), document ×1 (cos 0.88)”."""
    if not hint.has_embedding:
        return NO_EMBEDDING_TEXT
    parts = [f"{v.category} ×{v.count} (cos {v.max_cosine:.2f})" for v in hint.categories]
    if hint.without_category is not None:
        v = hint.without_category
        parts.append(f"{NO_CATEGORY_LABEL} ×{v.count} (cos {v.max_cosine:.2f})")
    return ", ".join(parts) if parts else NO_NEIGHBORS_TEXT


def find_review_candidates(
    records: Sequence[PhotoRecord], analyses: dict[int, PhotoAnalysis]
) -> list[tuple[PhotoRecord, PhotoAnalysis]]:
    """Zdjęcia z analizą `keep_hint = review`. Bez analizy nie trafiają do sekcji."""
    result: list[tuple[PhotoRecord, PhotoAnalysis]] = []
    for record in records:
        analysis = analyses.get(record.id) if record.id is not None else None
        if analysis is not None and analysis.keep_hint == KeepHint.REVIEW:
            result.append((record, analysis))
    return result


def rank_distinct_neighbors(
    normalized: np.ndarray,
    shas: Sequence[str | None],
    query_row: int,
    k: int,
) -> list[tuple[int, float]]:
    """Do `k` najbliższych różnych treści wiersza `query_row` (cos, bez niego samego).

    Reguła deduplikacji: wiersze o tym samym sha256 to jedna treść i liczą się raz. Zostaje
    kopia o najwyższym podobieństwie. Zdjęcie nie jest własnym sąsiadem, a wiersze o tym
    samym sha256 co zapytanie (kopie tego samego pliku) są pomijane całkowicie. Zdjęcia bez
    sha256 są odrębne. Deduplikacja działa przed cięciem do `k`, więc `k` to liczba różnych
    treści innych niż zapytanie.

    `normalized` to macierz z wierszami o długości 1 (`normalize_rows`). Zwraca pary
    (indeks wiersza, cos) posortowane malejąco; przy remisie niższy indeks wcześniej.
    """
    if k < 1:
        raise ValueError("k musi być >= 1")
    scores = normalized @ normalized[query_row]
    order = (-scores).argsort(kind="stable").tolist()  # stabilny: remis -> niższy indeks
    query_sha = shas[query_row]
    seen: set[tuple[str, str | int]] = set()
    chosen: list[tuple[int, float]] = []
    for row in order:
        if row == query_row:
            continue
        sha = shas[row]
        if query_sha is not None and sha == query_sha:
            continue  # kopia zdjęcia przeglądanego nie jest jego sąsiadem
        key = ("sha256", sha) if sha is not None else ("row", row)
        if key in seen:
            continue
        seen.add(key)
        chosen.append((row, float(scores[row])))
        if len(chosen) == k:
            break
    return chosen


_SHA256_BY_IDS = text("SELECT id, sha256 FROM photos WHERE id = ANY(:ids)").bindparams(
    bindparam("ids", type_=ARRAY(BigInteger))
)


def _sha256_by_row(conn: Connection, refs: Sequence[PhotoRef]) -> list[str | None]:
    """sha256 zdjęć w kolejności `refs`; jedno zapytanie na cały przebieg."""
    if not refs:
        return []
    rows = conn.execute(_SHA256_BY_IDS, {"ids": [ref.photo_id for ref in refs]}).mappings()
    by_id = {int(r["id"]): r["sha256"] for r in rows}
    return [by_id.get(ref.photo_id) for ref in refs]


def build_review(
    conn: Connection,
    records: Sequence[PhotoRecord],
    model: str,
    embedding_model: str,
    k: int,
) -> ReviewSection:
    """Sekcja do przeglądu dla `model`. Czyta bazę; nic nie zapisuje.

    Wektory `embedding_model` wczytywane są raz na cały przebieg (tylko gdy są zdjęcia do
    przeglądu). Top-k liczone jest w pamięci na jednej znormalizowanej macierzy. Sąsiedzi
    są deduplikowani po sha256 (zob. `rank_distinct_neighbors`), więc kopie jednego pliku
    nie zawyżają liczników kategorii. Kopie samego zdjęcia przeglądanego (ten sam sha256)
    nie są podpowiedzią i są pomijane. Analizy sąsiadów pobierane są jednym zapytaniem.
    Zdjęcie bez wektora dostaje `NO_EMBEDDING_HINT`.
    """
    analyses = list_analyses_for_photos(conn, [r.id for r in records if r.id is not None], model)
    candidates = find_review_candidates(records, analyses)
    if not candidates:
        return ReviewSection(model=model, neighbors_k=k, embedding_model=embedding_model, items=[])

    vectors: ModelVectors = load_vectors(conn, embedding_model)
    row_of = {ref.photo_id: i for i, ref in enumerate(vectors.refs)}
    tops: dict[int, list[tuple[int, float]]] = {}  # photo id -> sąsiedzi (indeks wiersza, cos)
    if vectors.refs:
        normalized = normalize_rows(vectors.matrix)
        shas = _sha256_by_row(conn, vectors.refs)
        for record, _ in candidates:
            assert record.id is not None  # zapewnione przez find_review_candidates
            row = row_of.get(record.id)
            if row is not None:
                tops[record.id] = rank_distinct_neighbors(normalized, shas, row, k)

    neighbor_ids = sorted({vectors.refs[row].photo_id for top in tops.values() for row, _ in top})
    neighbor_analyses = list_analyses_for_photos(conn, neighbor_ids, model)

    items: list[ReviewItem] = []
    for record, analysis in candidates:
        assert record.id is not None
        top = tops.get(record.id)
        if top is None:
            items.append(ReviewItem(record, analysis, NO_EMBEDDING_HINT))
            continue
        votes = []
        for row, score in top:
            neighbor = neighbor_analyses.get(vectors.refs[row].photo_id)
            votes.append((score, str(neighbor.category) if neighbor is not None else None))
        items.append(ReviewItem(record, analysis, summarize_neighbors(votes)))
    return ReviewSection(model=model, neighbors_k=k, embedding_model=embedding_model, items=items)
