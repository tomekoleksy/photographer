"""Wyszukiwanie podobnych zdjęć na wektorach zapisanych w bazie (numpy w pamięci).

Świadoma decyzja (T4): bez pgvector. Wektory danego modelu ładowane są do pamięci
i porównywane w numpy. Wektory są w tabeli `photo_embeddings`, więc kolumnę `model_name`
zawsze filtrujemy: wymiary różnych modeli nigdy się nie mieszają.
"""

from dataclasses import dataclass

import numpy as np
from photo_core.tables import photo_embeddings, photos
from sqlalchemy import Connection, select

from photo_embeddings.similarity import cosine_top_k, group_by_threshold


@dataclass(frozen=True)
class PhotoRef:
    photo_id: int
    path: str


@dataclass(frozen=True)
class Neighbor:
    photo: PhotoRef
    score: float  # podobieństwo kosinusowe, w [-1, 1]


@dataclass(frozen=True)
class ModelVectors:
    refs: list[PhotoRef]
    matrix: np.ndarray  # kształt (n, dim), float32, wiersze nieznormalizowane

    def index_of(self, photo_id: int) -> int | None:
        for i, ref in enumerate(self.refs):
            if ref.photo_id == photo_id:
                return i
        return None


def load_vectors(conn: Connection, model_name: str) -> ModelVectors:
    """Pobiera wszystkie wektory danego modelu. Rzuca `ValueError`, gdy wymiary są niespójne."""
    stmt = (
        select(photo_embeddings.c.photo_id, photos.c.path, photo_embeddings.c.vector)
        .join(photos, photos.c.id == photo_embeddings.c.photo_id)
        .where(photo_embeddings.c.model_name == model_name)
        .order_by(photos.c.path)
    )
    rows = conn.execute(stmt).mappings().all()
    if not rows:
        return ModelVectors(refs=[], matrix=np.zeros((0, 0), dtype=np.float32))
    dims = {len(r["vector"]) for r in rows}
    if len(dims) != 1:
        raise ValueError(f"model {model_name!r} ma wektory o różnych długościach: {sorted(dims)}")
    refs = [PhotoRef(photo_id=int(r["photo_id"]), path=r["path"]) for r in rows]
    matrix = np.array([r["vector"] for r in rows], dtype=np.float32)
    return ModelVectors(refs=refs, matrix=matrix)


def most_similar(conn: Connection, photo_id: int, model_name: str, k: int = 10) -> list[Neighbor]:
    """k najbardziej podobnych zdjęć do `photo_id` (cosine, bez samego zdjęcia).

    Rzuca `LookupError`, gdy zdjęcie nie ma wektora dla `model_name`.
    """
    vectors = load_vectors(conn, model_name)
    query = vectors.index_of(photo_id)
    if query is None:
        raise LookupError(f"zdjęcie {photo_id} nie ma embeddingu modelu {model_name!r}")
    top = cosine_top_k(vectors.matrix, query, k)
    return [Neighbor(photo=vectors.refs[i], score=score) for i, score in top]


def group_similar(conn: Connection, model_name: str, threshold: float) -> list[list[PhotoRef]]:
    """Grupy zdjęć połączonych łańcuchem par o podobieństwie >= `threshold` (union-find)."""
    vectors = load_vectors(conn, model_name)
    if not vectors.refs:
        return []
    groups = group_by_threshold(vectors.matrix, threshold)
    return [[vectors.refs[i] for i in group] for group in groups]
