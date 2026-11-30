import numpy as np
import pytest
from photo_embeddings.similarity import cosine_top_k, group_by_threshold, normalize_rows


def test_normalize_rows_gives_unit_length_and_keeps_zero_row() -> None:
    m = np.array([[3.0, 4.0], [0.0, 0.0]], dtype=np.float32)
    out = normalize_rows(m)
    assert np.allclose(out[0], [0.6, 0.8])
    assert np.allclose(out[1], [0.0, 0.0])


def test_normalize_rows_rejects_non_2d() -> None:
    with pytest.raises(ValueError):
        normalize_rows(np.array([1.0, 2.0]))


def test_cosine_top_k_orders_by_similarity_and_skips_query() -> None:
    m = np.array(
        [
            [1.0, 0.0],  # 0: zapytanie
            [0.9, 0.1],  # 1: bardzo blisko
            [0.0, 1.0],  # 2: prostopadły
            [-1.0, 0.0],  # 3: przeciwny
            [1.0, 0.05],  # 4: blisko
        ]
    )
    top = cosine_top_k(m, query_index=0, k=3)
    assert [i for i, _ in top] == [4, 1, 2]
    assert top[0][1] > top[1][1] > top[2][1]
    assert 0 not in [i for i, _ in top]


def test_cosine_top_k_ignores_vector_length() -> None:
    # Ten sam kierunek, inna długość: kosinus ma być równy 1.
    m = np.array([[1.0, 0.0], [5.0, 0.0], [0.0, 2.0]])
    top = cosine_top_k(m, query_index=0, k=1)
    assert top[0][0] == 1
    assert top[0][1] == pytest.approx(1.0)


def test_cosine_top_k_breaks_ties_by_lower_index() -> None:
    m = np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
    assert [i for i, _ in cosine_top_k(m, 0, 2)] == [1, 2]


def test_cosine_top_k_k_larger_than_population() -> None:
    m = np.eye(3)
    assert len(cosine_top_k(m, 0, 10)) == 2


def test_cosine_top_k_validates_arguments() -> None:
    m = np.eye(2)
    with pytest.raises(ValueError):
        cosine_top_k(m, 0, 0)
    with pytest.raises(IndexError):
        cosine_top_k(m, 5, 1)


def test_group_by_threshold_finds_chains_transitively() -> None:
    # 0~1 i 1~2 (łańcuch), 0 i 2 nie są bezpośrednio podobne. Zdjęcie 3 osobno, 4 i 5 razem.
    m = np.array(
        [
            [1.0, 0.0],
            [0.95, 0.31],
            [0.7, 0.71],
            [0.0, 1.0],
            [-1.0, 0.0],
            [-0.99, 0.14],
        ]
    )
    cos01 = float(np.dot(normalize_rows(m)[0], normalize_rows(m)[1]))
    cos12 = float(np.dot(normalize_rows(m)[1], normalize_rows(m)[2]))
    cos02 = float(np.dot(normalize_rows(m)[0], normalize_rows(m)[2]))
    threshold = min(cos01, cos12) - 1e-6
    assert cos02 < threshold  # sanity: para 0-2 pod progiem, więc grupa idzie łańcuchem

    groups = group_by_threshold(m, threshold)
    assert [0, 1, 2] in groups
    assert [4, 5] in groups
    assert all(3 not in g for g in groups)


def test_group_by_threshold_returns_only_groups_of_two_or_more() -> None:
    m = np.eye(4)
    assert group_by_threshold(m, 0.5) == []


def test_group_by_threshold_is_deterministic_and_sorted() -> None:
    m = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0], [0.0, 1.0]])
    groups = group_by_threshold(m, 0.99)
    assert groups == [[0, 2], [1, 3]]


def test_group_by_threshold_validates_threshold() -> None:
    with pytest.raises(ValueError):
        group_by_threshold(np.eye(2), 1.5)
