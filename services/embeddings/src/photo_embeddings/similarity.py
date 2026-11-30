"""Czysta logika podobieństwa kosinusowego (numpy, bez bazy danych).

Wejściem jest macierz (n, dim) wektorów. Funkcje normalizują wiersze, więc wynik nie zależy
od tego, czy wektory były znormalizowane przy zapisie.
"""

import numpy as np

# Rozmiar bloku wierszy przy liczeniu par, żeby nie tworzyć macierzy n x n naraz.
_BLOCK_ROWS = 1024


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """Zwraca kopię macierzy z wierszami o długości 1 (wiersz zerowy zostaje zerowy)."""
    x = np.asarray(matrix, dtype=np.float32)
    if x.ndim != 2:
        raise ValueError(f"oczekiwano macierzy 2D, dostano kształt {x.shape}")
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return x / norms


def cosine_top_k(matrix: np.ndarray, query_index: int, k: int) -> list[tuple[int, float]]:
    """Indeksy i podobieństwa k najbliższych wierszy do wiersza `query_index` (bez niego samego).

    Wynik posortowany malejąco po podobieństwie; przy remisie niższy indeks wcześniej.
    """
    if k < 1:
        raise ValueError("k musi być >= 1")
    x = normalize_rows(matrix)
    n = x.shape[0]
    if not 0 <= query_index < n:
        raise IndexError(f"query_index {query_index} poza zakresem 0..{n - 1}")
    scores = x @ x[query_index]
    scores[query_index] = -np.inf
    candidates = np.arange(n)
    candidates = candidates[candidates != query_index]
    order = sorted(candidates.tolist(), key=lambda i: (-float(scores[i]), i))
    return [(i, float(scores[i])) for i in order[:k]]


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]  # path halving
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Mniejszy indeks zostaje korzeniem, żeby wynik był deterministyczny.
            lo, hi = (ra, rb) if ra < rb else (rb, ra)
            self.parent[hi] = lo


def group_by_threshold(matrix: np.ndarray, threshold: float) -> list[list[int]]:
    """Grupuje wiersze, których podobieństwo kosinusowe >= `threshold` (domknięcie przechodnie).

    Zwraca tylko grupy z co najmniej dwoma elementami. Indeksy w grupach są rosnące,
    grupy posortowane po pierwszym indeksie.
    """
    if not -1.0 <= threshold <= 1.0:
        raise ValueError("threshold musi być w przedziale [-1, 1]")
    x = normalize_rows(matrix)
    n = x.shape[0]
    uf = _UnionFind(n)
    for start in range(0, n, _BLOCK_ROWS):
        end = min(start + _BLOCK_ROWS, n)
        sims = x[start:end] @ x.T
        rows, cols = np.nonzero(sims >= threshold)
        for r, c in zip(rows.tolist(), cols.tolist(), strict=True):
            i = start + r
            if c > i:
                uf.union(i, c)
    members: dict[int, list[int]] = {}
    for i in range(n):
        members.setdefault(uf.find(i), []).append(i)
    groups = [sorted(g) for g in members.values() if len(g) >= 2]
    return sorted(groups, key=lambda g: g[0])
