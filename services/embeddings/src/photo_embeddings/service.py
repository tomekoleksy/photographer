"""Pipeline embeddingów: pobranie kandydatów z bazy, kodowanie w batchach, zapis.

Zasady:
- kandydaci to zdjęcia bez wektora dla danego modelu (`list_photos_without_embedding`),
  więc drugi przebieg nic nie zapisuje (idempotencja);
- błąd pojedynczego zdjęcia (np. uszkodzony plik) jest logowany i pomijany, batch leci dalej;
- zapis jednego batcha jest w transakcji;
- status `scanned` przechodzi na `embedded`; inne statusy (np. `analyzed`) zostają bez zmian,
  żeby nie cofać etapu z T5;
- gdy w bazie są wektory z innym modelem, zapisujemy ostrzeżenie. Wymiary się nie mieszają,
  bo każde wyszukiwanie filtruje po `model_name`.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from photo_core.enums import ProcessingStatus
from photo_core.models import EmbeddingRecord, PhotoRecord
from photo_core.repository import (
    list_photos_without_embedding,
    update_status,
    upsert_embedding,
)
from photo_core.tables import photo_embeddings
from PIL import Image
from sqlalchemy import Connection, Engine, func, select

from photo_embeddings.encoder import ImageEncoder, check_output
from photo_embeddings.images import load_image

log = logging.getLogger(__name__)


@dataclass
class EmbedReport:
    model_name: str
    candidates: int = 0
    embedded: int = 0
    failed_paths: list[str] = field(default_factory=list)
    other_models: dict[str, int] = field(default_factory=dict)


def find_other_models(conn: Connection, model_name: str) -> dict[str, int]:
    """Modele inne niż `model_name`, które mają wektory w bazie, z liczbą wierszy."""
    count = func.count().label("n")
    stmt = (
        select(photo_embeddings.c.model_name, count)
        .where(photo_embeddings.c.model_name != model_name)
        .group_by(photo_embeddings.c.model_name)
        .order_by(photo_embeddings.c.model_name)
    )
    return {str(r["model_name"]): int(r["n"]) for r in conn.execute(stmt).mappings()}


def mismatch_message(current: str, others: dict[str, int]) -> str | None:
    """Tekst ostrzeżenia o zmianie modelu albo `None`, gdy nie ma innych modeli."""
    if not others:
        return None
    details = ", ".join(f"{name} ({n} wektorów)" for name, n in others.items())
    return (
        f"W bazie są embeddingi z innym modelem: {details}. Bieżący model: {current}. "
        "Wymiary nie są mieszane (wyszukiwanie filtruje po model_name); "
        "nowe wektory trafiają do osobnych wierszy."
    )


def _encode_batch(
    encoder: ImageEncoder,
    loaded: Sequence[tuple[PhotoRecord, Image.Image]],
    report: EmbedReport,
) -> list[tuple[PhotoRecord, np.ndarray]]:
    """Koduje batch. Gdy batch się nie uda, koduje zdjęcia pojedynczo, żeby odizolować błąd."""
    images = [img for _, img in loaded]
    try:
        vectors = check_output(encoder.encode(images), len(images), encoder.dim)
        return [(photo, vectors[i]) for i, (photo, _) in enumerate(loaded)]
    except Exception as exc:
        log.warning("batch nieudany (%s), koduję pojedynczo", exc)

    result: list[tuple[PhotoRecord, np.ndarray]] = []
    for photo, img in loaded:
        try:
            vec = check_output(encoder.encode([img]), 1, encoder.dim)[0]
        except Exception as exc:
            log.error("pomijam %s: błąd kodowania: %s", photo.path, exc)
            report.failed_paths.append(photo.path)
            continue
        result.append((photo, vec))
    return result


def embed_pending(
    engine: Engine,
    encoder: ImageEncoder,
    batch_size: int = 32,
) -> EmbedReport:
    """Liczy i zapisuje wektory dla wszystkich zdjęć bez embeddingu tego modelu.

    Przyjmuje `Engine`, a nie połączenie: każdy batch zapisuje w osobnej transakcji
    (`engine.begin()`). Połączenie z `connect()` (AUTOCOMMIT) nie grupuje zapisów.
    """
    if batch_size < 1:
        raise ValueError("batch_size musi być >= 1")
    model_name = encoder.model_name
    report = EmbedReport(model_name=model_name)

    with engine.connect() as conn:
        report.other_models = find_other_models(conn, model_name)
        candidates = list_photos_without_embedding(conn, model_name)
    warning = mismatch_message(model_name, report.other_models)
    if warning:
        log.warning("%s", warning)

    report.candidates = len(candidates)
    log.info("kandydatów do embeddingu (%s): %d", model_name, len(candidates))

    for start in range(0, len(candidates), batch_size):
        chunk = candidates[start : start + batch_size]
        loaded: list[tuple[PhotoRecord, Image.Image]] = []
        for photo in chunk:
            try:
                loaded.append((photo, load_image(photo.path)))
            except Exception as exc:
                log.error("pomijam %s: nie udało się wczytać obrazu: %s", photo.path, exc)
                report.failed_paths.append(photo.path)
        if not loaded:
            continue

        encoded = _encode_batch(encoder, loaded, report)
        with engine.begin() as tx:
            for photo, vector in encoded:
                if photo.id is None:
                    raise ValueError(f"zdjęcie bez id w bazie: {photo.path}")
                upsert_embedding(
                    tx,
                    EmbeddingRecord(
                        photo_id=photo.id,
                        vector=vector.tolist(),
                        model_name=model_name,
                        dim=encoder.dim,
                    ),
                )
                if photo.status == ProcessingStatus.SCANNED:
                    update_status(tx, photo.path, ProcessingStatus.EMBEDDED)
        report.embedded += len(encoded)
        log.info("zapisano %d/%d", report.embedded, report.candidates)

    return report
