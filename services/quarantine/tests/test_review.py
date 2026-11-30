"""Sekcja „do przejrzenia”: podpowiedź sąsiadów, formaty raportu, zapis do bazy (docker)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest
from photo_core import (
    EmbeddingRecord,
    KeepHint,
    PhotoAnalysis,
    PhotoCategory,
    PhotoRecord,
    ProcessingStatus,
    upsert_analysis,
    upsert_embedding,
    upsert_photo,
)
from photo_embeddings.search import ModelVectors, PhotoRef
from photo_embeddings.similarity import cosine_top_k, normalize_rows
from photo_quarantine import cli
from photo_quarantine import review as review_mod
from photo_quarantine.analysis import Thresholds, analyze
from photo_quarantine.config import resolve_review_model
from photo_quarantine.report import to_console, to_csv, to_json
from photo_quarantine.review import (
    NO_EMBEDDING_HINT,
    NO_EMBEDDING_TEXT,
    ReviewItem,
    ReviewSection,
    build_review,
    find_review_candidates,
    format_hint,
    rank_distinct_neighbors,
    summarize_neighbors,
)
from sqlalchemy import text

MODEL = "fake-vlm@prompt-v1"
EMBED = "fake:embed-test"
SHA_1 = "1" * 64
SHA_2 = "2" * 64
SHA_3 = "3" * 64
SHA_4 = "4" * 64
SHA_5 = "5" * 64


def _analysis(sha: str, category: str, keep: KeepHint, confidence: float = 0.4) -> PhotoAnalysis:
    return PhotoAnalysis(
        sha256=sha,
        model=MODEL,
        category=PhotoCategory(category),
        confidence=confidence,
        confidence_reason="nietypowe ujęcie" if confidence < 0.5 else None,
        keep_hint=keep,
    )


# --- bez bazy -------------------------------------------------------------------------------


def test_summarize_counts_categories_and_max_cosine():
    hint = summarize_neighbors(
        [
            (0.91, "receipt"),
            (0.95, "receipt"),
            (0.90, "receipt"),
            (0.88, "document"),
            (0.85, None),
            (0.80, None),
        ]
    )
    assert hint.has_embedding is True
    receipt, document = hint.categories
    assert (receipt.category, receipt.count, receipt.max_cosine) == ("receipt", 3, 0.95)
    assert (document.category, document.count, document.max_cosine) == ("document", 1, 0.88)
    assert hint.without_category is not None
    assert (hint.without_category.count, hint.without_category.max_cosine) == (2, 0.85)


def test_summarize_orders_by_count_then_cosine():
    hint = summarize_neighbors([(0.70, "meme"), (0.99, "document"), (0.80, "meme")])
    assert [c.category for c in hint.categories] == ["meme", "document"]


def test_format_hint_text():
    hint = summarize_neighbors(
        [(0.91, "receipt"), (0.95, "receipt"), (0.88, "document"), (0.85, None)]
    )
    assert format_hint(hint) == (
        "receipt ×2 (cos 0.95), document ×1 (cos 0.88), bez kategorii ×1 (cos 0.85)"
    )


def test_format_hint_only_unanalysed_neighbors():
    assert format_hint(summarize_neighbors([(0.9, None), (0.5, None)])) == (
        "bez kategorii ×2 (cos 0.90)"
    )


def test_format_hint_no_neighbors_and_no_embedding():
    assert format_hint(summarize_neighbors([])) == "brak sąsiadów z embeddingiem"
    assert (
        format_hint(NO_EMBEDDING_HINT) == NO_EMBEDDING_TEXT == "brak embeddingu, brak podpowiedzi"
    )


def test_find_review_candidates_skips_missing_analysis_and_other_hints(make_record):
    with_review = make_record("/p/a.jpg", b"a", record_id=1)
    with_keep = make_record("/p/b.jpg", b"b", record_id=2)
    no_analysis = make_record("/p/c.jpg", b"c", record_id=3)
    analyses = {
        1: _analysis(SHA_1, "other", KeepHint.REVIEW),
        2: _analysis(SHA_2, "receipt", KeepHint.KEEP, confidence=0.9),
    }
    found = find_review_candidates([with_review, with_keep, no_analysis], analyses)
    assert [record.path for record, _ in found] == [with_review.path]


def test_resolve_review_model_cli_over_env():
    assert resolve_review_model({"QUARANTINE_REVIEW_MODEL": "env@p"}, "cli@p") == "cli@p"
    assert resolve_review_model({"QUARANTINE_REVIEW_MODEL": " env@p "}, None) == "env@p"
    assert resolve_review_model({"QUARANTINE_REVIEW_MODEL": "  "}, None) is None
    assert resolve_review_model({}, None) is None


def _sample_report(make_record):
    record = make_record("/photos/a.jpg", b"review bytes", record_id=1, contrast=50, sharpness=200)
    other = make_record("/photos/b.jpg", b"other bytes", record_id=2, contrast=50, sharpness=200)
    analysis = analyze([record, other], Thresholds())
    item = ReviewItem(
        record=record,
        analysis=_analysis(record.sha256, "other", KeepHint.REVIEW),
        hint=summarize_neighbors([(0.91, "receipt"), (0.88, "receipt"), (0.7, None)]),
    )
    review = ReviewSection(model=MODEL, neighbors_k=3, embedding_model=EMBED, items=[item])
    return analysis, review


def test_console_contains_review_section(make_record):
    analysis, review = _sample_report(make_record)
    text = to_console(analysis, review)
    assert "== Do przejrzenia (model fake-vlm@prompt-v1, sąsiedzi k=3" in text
    assert "/photos/a.jpg" in text
    assert "kategoria other | pewność 0.40 | nietypowe ujęcie" in text
    assert "podpowiedź sąsiadów: receipt ×2 (cos 0.91), bez kategorii ×1 (cos 0.70)" in text
    # Sekcja wcześniejsza zostaje, a stopka jest na końcu.
    assert text.index("== Bliskie kopie") < text.index("== Do przejrzenia")
    assert text.rstrip().endswith("patrz `move --help`.")


def test_console_review_skipped_without_model(make_record):
    analysis, _ = _sample_report(make_record)
    text = to_console(analysis)
    assert "== Do przejrzenia: pominięto (brak modelu" in text


def test_json_has_review_object(make_record):
    analysis, review = _sample_report(make_record)
    data = json.loads(to_json(analysis, review))
    assert set(data) >= {"duplicates_sha256", "near_duplicates_phash", "candidates", "review"}
    item = data["review"]["items"][0]
    assert item["path"] == "/photos/a.jpg"
    assert item["category"] == "other"
    assert item["confidence_reason"] == "nietypowe ujęcie"
    assert item["neighbor_hint"]["has_embedding"] is True
    assert item["neighbor_hint"]["categories"][0] == {
        "category": "receipt",
        "count": 2,
        "max_cosine": 0.91,
    }
    assert item["neighbor_hint"]["without_category"]["count"] == 1
    assert "receipt ×2" in item["neighbor_hint"]["text"]


def test_json_review_null_model_when_not_computed(make_record):
    analysis, _ = _sample_report(make_record)
    data = json.loads(to_json(analysis))
    assert data["review"] == {
        "model": None,
        "neighbors_k": None,
        "embedding_model": None,
        "items": [],
    }


def test_csv_appends_review_rows(make_record):
    analysis, review = _sample_report(make_record)
    rows = list(csv.DictReader(io.StringIO(to_csv(analysis, review))))
    review_rows = [row for row in rows if row["kind"] == "review"]
    assert len(review_rows) == 1
    row = review_rows[0]
    assert row["path"] == "/photos/a.jpg"
    assert row["category"] == "other"
    assert row["confidence"] == "0.4"
    assert row["confidence_reason"] == "nietypowe ujęcie"
    assert row["neighbor_hint"].startswith("receipt ×2")
    # Stare wiersze nadal mają swoje kolumny; nowe są puste.
    assert all(r["category"] == "" for r in rows if r["kind"] != "review")


def _fake_vectors(vectors_by_id: dict[int, tuple[float, ...]]) -> ModelVectors:
    ids = sorted(vectors_by_id)
    refs = [PhotoRef(photo_id=i, path=f"/v/{i}.jpg") for i in ids]
    return ModelVectors(refs=refs, matrix=np.array([vectors_by_id[i] for i in ids], np.float32))


@pytest.fixture
def fake_db(monkeypatch):
    """Zastępuje odczyty bazy w `review` atrapami. Liczy wczytania wektorów (`loads`)."""
    state: dict[str, Any] = {"loads": 0, "vectors": {}, "shas": {}, "analyses": {}}

    def load(conn, model_name):
        state["loads"] += 1
        return _fake_vectors(state["vectors"])

    def analyses(conn, photo_ids, model):
        return {i: state["analyses"][i] for i in photo_ids if i in state["analyses"]}

    def shas(conn, refs):
        return [state["shas"][ref.photo_id] for ref in refs]

    monkeypatch.setattr(review_mod, "load_vectors", load)
    monkeypatch.setattr(review_mod, "list_analyses_for_photos", analyses)
    monkeypatch.setattr(review_mod, "_sha256_by_row", shas)
    return state


def test_rank_matches_cosine_top_k_without_duplicates():
    matrix = np.array(
        [[1, 0, 0], [0.9, 0.1, 0], [0.95, 0, 0.05], [0.8, 0.2, 0], [0, 1, 0], [0, 0, 1]],
        dtype=np.float32,
    )
    shas = [f"s{i}" for i in range(len(matrix))]
    normalized = normalize_rows(matrix)
    for query in range(len(matrix)):
        expected = cosine_top_k(matrix, query, 3)
        got = rank_distinct_neighbors(normalized, shas, query, 3)
        assert [i for i, _ in got] == [i for i, _ in expected]
        assert [s for _, s in got] == pytest.approx([s for _, s in expected])


def test_rank_collapses_copies_and_excludes_self():
    matrix = np.array(
        [[1, 0, 0], [1, 0, 0], [0.9, 0.1, 0], [0.95, 0.05, 0], [0.5, 0.5, 0]], dtype=np.float32
    )
    shas = ["A", "A", "B", "B", "C"]
    got = rank_distinct_neighbors(normalize_rows(matrix), shas, 0, 5)
    # Kopia zapytania (wiersz 1, sha A) jest pomijana; z kopii B zostaje mocniejsza (wiersz 3).
    assert [i for i, _ in got] == [3, 4]


def test_rank_excludes_query_copies_but_keeps_other_neighbors_once():
    # X (wiersz 0) ma kopię Y (wiersz 1) o tym samym sha256.
    # Z (wiersz 2) ma inny sha256 i jego sąsiadem jest X, a Y też jest blisko.
    matrix = np.array([[1, 0, 0], [1, 0, 0], [0.9, 0.1, 0]], dtype=np.float32)
    shas = ["X", "X", "Z"]
    normalized = normalize_rows(matrix)
    # Dla X kopia Y nie pojawia się w podpowiedzi.
    assert [i for i, _ in rank_distinct_neighbors(normalized, shas, 0, 3)] == [2]
    # Dla Z: X i jego kopia Y to ta sama treść, więc X wchodzi raz.
    assert [i for i, _ in rank_distinct_neighbors(normalized, shas, 2, 3)] == [0]


def test_rank_without_sha_rows_stay_distinct():
    matrix = np.array([[1, 0, 0], [1, 0, 0], [0.9, 0.1, 0]], dtype=np.float32)
    got = rank_distinct_neighbors(normalize_rows(matrix), [None, None, None], 0, 3)
    assert [i for i, _ in got] == [1, 2]


def test_build_review_loads_vectors_once_and_counts_copies_once(make_record, fake_db):
    layout = {
        1: (b"A", (1.0, 0.0, 0.0)),  # zdjęcie do przeglądu
        2: (b"A", (1.0, 0.0, 0.0)),  # kopia zdjęcia do przeglądu
        3: (b"B", (0.9, 0.1, 0.0)),  # kopia B, słabsza
        4: (b"B", (0.95, 0.05, 0.0)),  # kopia B, mocniejsza
        5: (b"C", (0.5, 0.5, 0.0)),  # sąsiad, kategoria document
        6: (b"D", (0.0, 1.0, 0.0)),  # sąsiad bez analizy
        7: (b"F", None),  # do przeglądu, bez embeddingu
    }
    records = [
        make_record(f"/photos/{i}.jpg", content, record_id=i) for i, (content, _) in layout.items()
    ]
    shas = {i: hashlib.sha256(content).hexdigest() for i, (content, _) in layout.items()}
    fake_db["vectors"] = {i: vec for i, (_, vec) in layout.items() if vec is not None}
    fake_db["shas"] = shas
    keep = {
        1: _analysis(shas[1], "other", KeepHint.REVIEW),
        2: _analysis(shas[2], "other", KeepHint.REVIEW),
        3: _analysis(shas[3], "receipt", KeepHint.KEEP, 0.9),
        4: _analysis(shas[4], "receipt", KeepHint.KEEP, 0.9),
        5: _analysis(shas[5], "document", KeepHint.KEEP, 0.9),
        7: _analysis(shas[7], "uniform", KeepHint.REVIEW),
    }
    fake_db["analyses"] = keep

    review = build_review(None, records, MODEL, EMBED, 3)

    assert fake_db["loads"] == 1  # wektory raz, nie raz na zdjęcie
    items = {item.record.id: item for item in review.items}
    assert set(items) == {1, 2, 7}
    assert items[7].hint == NO_EMBEDDING_HINT
    # Kopia zapytania (zdjęcie 2, ten sam sha256) nie jest podpowiedzią.
    # Top 3 różne treści bez A: B (najlepsza kopia), C, D (bez analizy).
    # Wcześniej kopie B zajmowały dwa miejsca i dawały „receipt ×2”.
    hint = items[1].hint
    assert [(c.category, c.count) for c in hint.categories] == [
        ("receipt", 1),
        ("document", 1),
    ]
    receipt = hint.categories[0]
    assert receipt.max_cosine == pytest.approx(0.95 / math.sqrt(0.95**2 + 0.05**2), abs=1e-6)
    assert hint.without_category is not None
    assert hint.without_category.count == 1
    # Ta sama reguła dla kopii: zdjęcie 1 nie pojawia się jako sąsiad zdjęcia 2.
    assert items[2].hint == items[1].hint


def test_build_review_without_candidates_does_not_load_vectors(make_record, fake_db):
    records = [make_record("/photos/a.jpg", b"a", record_id=1)]
    fake_db["vectors"] = {1: (1.0, 0.0, 0.0)}
    fake_db["shas"] = {1: hashlib.sha256(b"a").hexdigest()}
    fake_db["analyses"] = {1: _analysis(fake_db["shas"][1], "other", KeepHint.KEEP, 0.9)}

    review = build_review(None, records, MODEL, EMBED, 3)

    assert review.items == []
    assert fake_db["loads"] == 0


def test_single_photo_has_no_neighbors_and_never_counts_itself(make_record, fake_db):
    sha = hashlib.sha256(b"solo").hexdigest()
    records = [make_record("/photos/solo.jpg", b"solo", record_id=1)]
    fake_db["vectors"] = {1: (1.0, 0.0)}
    fake_db["shas"] = {1: sha}
    fake_db["analyses"] = {1: _analysis(sha, "other", KeepHint.REVIEW)}

    review = build_review(None, records, MODEL, EMBED, 5)

    assert format_hint(review.items[0].hint) == "brak sąsiadów z embeddingiem"
    assert fake_db["loads"] == 1


def test_neighbors_must_be_positive(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["report", "--neighbors", "0"])
    assert exc.value.code == 2
    assert "liczba sąsiadów" in capsys.readouterr().err


def test_report_help_mentions_new_options(capsys):
    with pytest.raises(SystemExit):
        cli.main(["report", "--help"])
    out = capsys.readouterr().out
    assert "--review-model" in out
    assert "--neighbors" in out
    assert "QUARANTINE_REVIEW_MODEL" in out


# --- z baza (testcontainers) ----------------------------------------------------------------


def _vec(*values: float) -> list[float]:
    return list(values)


@pytest.fixture
def review_db(db: Any) -> Any:
    """Zdjęcie do przeglądu z trzema sąsiadami, zdjęcie bez analizy, zdjęcie bez embeddingu."""

    def add(path: str, sha: str, vector: list[float] | None, analysis: PhotoAnalysis | None):
        photo_id = upsert_photo(
            db,
            PhotoRecord(
                path=path,
                sha256=sha,
                size_bytes=10,
                mtime=datetime(2024, 1, 1, tzinfo=UTC),
                status=ProcessingStatus.ANALYZED if analysis else ProcessingStatus.EMBEDDED,
            ),
        )
        if vector is not None:
            upsert_embedding(
                db,
                EmbeddingRecord(photo_id=photo_id, vector=vector, model_name=EMBED, dim=3),
            )
        if analysis is not None:
            upsert_analysis(db, analysis, photo_id)
        return photo_id

    add("/photos/review.jpg", SHA_1, _vec(1, 0, 0), _analysis(SHA_1, "other", KeepHint.REVIEW))
    add("/photos/r1.jpg", SHA_2, _vec(0.9, 0.1, 0), _analysis(SHA_2, "receipt", KeepHint.KEEP, 0.9))
    add(
        "/photos/r2.jpg",
        SHA_3,
        _vec(0.95, 0, 0.05),
        _analysis(SHA_3, "receipt", KeepHint.KEEP, 0.9),
    )
    add("/photos/u1.jpg", SHA_4, _vec(0.8, 0.2, 0), None)  # sąsiad bez analizy
    add(
        "/photos/far.jpg",
        "6" * 64,
        _vec(0, 1, 0),
        _analysis("6" * 64, "document", KeepHint.KEEP, 0.9),
    )
    # Bez analizy i z embeddingiem bliskim zapytania: nie może trafić do sekcji.
    add("/photos/noanalysis.jpg", SHA_5, _vec(0, 0, 1), None)
    # Analiza do przeglądu, ale bez embeddingu.
    add(
        "/photos/noemb.jpg",
        "7" * 64,
        None,
        _analysis("7" * 64, "uniform", KeepHint.REVIEW),
    )
    return db


def _snapshot(conn: Any) -> dict[str, list[dict[str, Any]]]:
    def rows(sql: str) -> list[dict[str, Any]]:
        return [dict(row) for row in conn.execute(text(sql)).mappings()]

    return {
        "photos": rows("SELECT * FROM photos ORDER BY id"),
        "photo_analysis": rows("SELECT * FROM photo_analysis ORDER BY id"),
        "photo_embeddings": rows("SELECT * FROM photo_embeddings ORDER BY photo_id, model_name"),
    }


@pytest.fixture
def db_env(pg_url, monkeypatch):
    monkeypatch.setenv("PHOTO_DB_URL", pg_url)
    monkeypatch.setenv("PHOTO_EMBED_MODEL", EMBED)
    monkeypatch.delenv("QUARANTINE_REVIEW_MODEL", raising=False)
    return pg_url


@pytest.mark.docker
def test_review_section_from_database(review_db, db_env, capsys):
    assert (
        cli.main(["report", "--format", "json", "--review-model", MODEL, "--neighbors", "3"]) == 0
    )
    review = json.loads(capsys.readouterr().out)["review"]

    assert review["model"] == MODEL
    assert review["embedding_model"] == EMBED
    assert review["neighbors_k"] == 3
    items = {item["path"]: item for item in review["items"]}
    # Zdjęcie bez analizy nie trafia do sekcji; tylko keep_hint=review.
    assert set(items) == {"/photos/noemb.jpg", "/photos/review.jpg"}

    hint = items["/photos/review.jpg"]["neighbor_hint"]
    # Top 3 sąsiedzi: r2 (receipt), r1 (receipt), u1 (bez analizy).
    assert [(c["category"], c["count"]) for c in hint["categories"]] == [("receipt", 2)]
    assert hint["without_category"]["count"] == 1
    assert hint["without_category"]["max_cosine"] == pytest.approx(0.97, abs=0.005)
    assert hint["text"].startswith("receipt ×2")

    # Zdjęcie bez embeddingu: sekcja z komunikatem, nie błąd.
    assert items["/photos/noemb.jpg"]["neighbor_hint"]["has_embedding"] is False
    assert items["/photos/noemb.jpg"]["neighbor_hint"]["text"] == NO_EMBEDDING_TEXT


@pytest.mark.docker
def test_review_console_shows_hint(review_db, db_env, capsys):
    assert cli.main(["report", "--review-model", MODEL, "--neighbors", "3"]) == 0
    out = capsys.readouterr().out
    assert "== Do przejrzenia (model fake-vlm@prompt-v1" in out
    assert "podpowiedź sąsiadów: receipt ×2" in out
    assert "brak embeddingu, brak podpowiedzi" in out
    assert "/photos/noanalysis.jpg" not in out.split("== Do przejrzenia")[1]


@pytest.mark.docker
def test_review_does_not_modify_database(review_db, db_env, tmp_path, capsys):
    before = _snapshot(review_db)

    assert cli.main(["report", "--review-model", MODEL, "--neighbors", "3"]) == 0
    assert cli.main(["report", "--format", "json", "--review-model", MODEL]) == 0
    assert cli.main(["report", "--format", "csv", "--review-model", MODEL]) == 0
    capsys.readouterr()

    assert _snapshot(review_db) == before


@pytest.mark.docker
def test_review_model_from_env(review_db, db_env, monkeypatch, capsys):
    monkeypatch.setenv("QUARANTINE_REVIEW_MODEL", MODEL)
    assert cli.main(["report", "--format", "json", "--neighbors", "3"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["review"]["model"] == MODEL
    assert len(data["review"]["items"]) == 2


@pytest.mark.docker
def test_review_skipped_without_model(review_db, db_env, capsys):
    assert cli.main(["report", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["review"]["model"] is None
    assert data["review"]["items"] == []
