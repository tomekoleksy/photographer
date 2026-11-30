"""Orkiestrator partii analizy VLM.

Dla każdego rekordu: najpierw cache po `(sha256, model@prompt_version)`; przy trafieniu
backend nie jest wywoływany. Przy braku wpisu czyta bajty pliku, sprawdza, czy hash
zgadza się z bazą, wywołuje backend i zapisuje wynik. Błąd pojedynczego zdjęcia
(IO, timeout, walidacja, zmieniony plik) jest logowany i liczony, ale nie przerywa partii.
Błędy bazy nie są łapane: przerywają partię, bo dotyczą wszystkich zdjęć.

Wynik zapisywany jest z `keep_hint` ustawionym regułą `review.decide_keep_hint`
(kategoria `other` i pewność poniżej progu idą do przeglądu) oraz z `confidence_reason`.
Cache działa po `"<model>@<PROMPT_VERSION>"`, więc wyniki z poprzednich wersji promptu
nie są mylone z nowymi.
"""

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

from photo_core import PhotoAnalysis, PhotoRecord
from sqlalchemy import Engine

from photo_classifier.backend import VisionBackend, cache_model_key
from photo_classifier.cache import AnalysisStore, PgAnalysisStore
from photo_classifier.config import load_classifier_settings
from photo_classifier.prompts import PROMPT_VERSION, render_prompt
from photo_classifier.review import decide_keep_hint
from photo_classifier.schema import VisionResult

logger = logging.getLogger(__name__)


class PhotoFileChangedError(RuntimeError):
    """Hash bajtów pliku nie zgadza się z `sha256` w bazie (plik zmieniony po skanie)."""


@dataclass
class BatchSummary:
    examined: int = 0
    ok: int = 0
    cache_hits: int = 0
    errors: int = 0
    skipped: int = 0
    failures: list[tuple[str, str]] = field(default_factory=list)


def run_batch(
    engine: Engine | None,
    backend: VisionBackend,
    photos: Iterable[PhotoRecord],
    *,
    max_items: int | None,
    store: AnalysisStore | None = None,
    review_threshold: float | None = None,
) -> BatchSummary:
    """Analizuje co najwyżej `max_items` rekordów (liczonych przed cache; `None` = bez limitu).

    `store` domyślnie to `PgAnalysisStore(engine)` (`engine` z `photo_core.make_engine()`).
    Podanie `store` pozwala uruchomić partię bez bazy (np. z `InMemoryStore` w testach);
    wtedy `engine` może być `None`.
    `review_threshold` domyślnie pochodzi z konfiguracji (`CLASSIFIER_REVIEW_CONFIDENCE`).
    Uwaga: wynik zapisany w cache ma keep_hint policzony progiem z chwili zapisu.
    """
    if max_items is not None and max_items < 0:
        raise ValueError("max_items nie może być ujemne")
    if backend.prompt_version != PROMPT_VERSION:
        raise ValueError(
            f"backend ma prompt_version={backend.prompt_version!r}, "
            f"a moduł używa {PROMPT_VERSION!r}"
        )
    if store is None:
        if engine is None:
            raise ValueError("podaj engine albo store")
        store = PgAnalysisStore(engine)
    if review_threshold is None:
        review_threshold = load_classifier_settings().review_confidence_threshold

    model_key = cache_model_key(backend)
    prompt = render_prompt()
    summary = BatchSummary()

    for record in islice(photos, max_items):
        summary.examined += 1
        if record.id is None or record.sha256 is None:
            summary.skipped += 1
            logger.info("Pominięto %s: brak id lub sha256", record.path)
            continue

        cached = store.get(record.sha256, model_key)
        if cached is not None:
            store.mark_analyzed(record)
            summary.cache_hits += 1
            continue

        try:
            analysis = _analyze_one(record, backend, prompt, model_key, review_threshold)
        except Exception as exc:  # błąd jednego zdjęcia nie może przerwać partii
            reason = f"{type(exc).__name__}: {exc}"
            logger.warning("Błąd analizy %s: %s", record.path, reason)
            summary.errors += 1
            summary.failures.append((record.path, reason))
            continue

        store.save(record, analysis)
        summary.ok += 1

    return summary


def _analyze_one(
    record: PhotoRecord,
    backend: VisionBackend,
    prompt: str,
    model_key: str,
    review_threshold: float,
) -> PhotoAnalysis:
    assert record.sha256 is not None  # sprawdza run_batch
    image = Path(record.path).read_bytes()
    actual = hashlib.sha256(image).hexdigest()
    if actual != record.sha256:
        raise PhotoFileChangedError(f"sha256 pliku {actual[:12]} != baza {record.sha256[:12]}")
    result = backend.analyze(image, prompt)
    return _to_analysis(result, record.sha256, model_key, review_threshold)


def _to_analysis(
    result: VisionResult, sha256: str, model_key: str, review_threshold: float
) -> PhotoAnalysis:
    return PhotoAnalysis(
        sha256=sha256,
        model=model_key,
        keep_hint=decide_keep_hint(result, review_threshold),
        **result.model_dump(exclude={"keep_hint"}),
    )
