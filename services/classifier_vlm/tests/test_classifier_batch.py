import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from photo_classifier.backend import cache_model_key
from photo_classifier.batch import run_batch
from photo_classifier.prompts import PROMPT_VERSION
from photo_classifier.schema import VisionResult, parse_vision_json
from photo_classifier.testing import FakeBackend, InMemoryStore
from photo_core import KeepHint, PhotoAnalysis, PhotoCategory, PhotoRecord, ProcessingStatus

MTIME = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)


def _write_photos(tmp_path: Path, contents: list[bytes]) -> list[PhotoRecord]:
    records: list[PhotoRecord] = []
    for i, data in enumerate(contents, start=1):
        path = tmp_path / f"foto_{i}.jpg"
        path.write_bytes(data)
        records.append(
            PhotoRecord(
                id=i,
                path=str(path),
                sha256=hashlib.sha256(data).hexdigest(),
                size_bytes=len(data),
                mtime=MTIME,
                status=ProcessingStatus.SCANNED,
            )
        )
    return records


IMAGES = [b"obraz-1", b"obraz-2", b"obraz-3", b"obraz-4"]


def test_cache_hit_does_not_call_backend(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:2])
    backend = FakeBackend()
    store = InMemoryStore()

    first = run_batch(None, backend, photos, max_items=None, store=store)
    assert first.ok == 2 and first.cache_hits == 0
    assert backend.call_count == 2

    second = run_batch(None, backend, photos, max_items=None, store=store)
    assert second.cache_hits == 2
    assert second.ok == 0
    assert backend.call_count == 2  # backend nie został wywołany ponownie


def test_saved_analysis_keyed_by_sha_and_model(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:1])
    backend = FakeBackend(model_name="fake-vlm")
    store = InMemoryStore()

    run_batch(None, backend, photos, max_items=None, store=store)

    key = cache_model_key(backend)
    assert key == f"fake-vlm@{PROMPT_VERSION}"
    saved = store.get(photos[0].sha256 or "", key)
    assert saved is not None
    assert saved.model == key
    assert saved.sha256 == photos[0].sha256
    assert store.get(photos[0].sha256 or "", "inny-model@prompt-v9") is None
    assert photos[0].path in store.analyzed_paths


def test_failure_of_one_photo_does_not_stop_batch(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:3])
    backend = FakeBackend(fail_for=[IMAGES[1]])  # drugie zdjęcie: timeout
    store = InMemoryStore()

    summary = run_batch(None, backend, photos, max_items=None, store=store)

    assert summary.examined == 3
    assert summary.ok == 2
    assert summary.errors == 1
    assert summary.failures[0][0] == photos[1].path
    assert "TimeoutError" in summary.failures[0][1]
    assert backend.call_count == 3


def test_missing_file_is_error_not_crash(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:2])
    Path(photos[0].path).unlink()
    summary = run_batch(None, FakeBackend(), photos, max_items=None, store=InMemoryStore())
    assert summary.errors == 1
    assert summary.ok == 1


def test_changed_file_is_error_and_not_cached(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:1])
    Path(photos[0].path).write_bytes(b"inna zawartosc po skanie")
    store = InMemoryStore()
    summary = run_batch(None, FakeBackend(), photos, max_items=None, store=store)
    assert summary.errors == 1
    assert store.analyses == {}


def test_invalid_model_output_is_error_for_single_photo(tmp_path: Path) -> None:
    class BadJsonBackend(FakeBackend):
        def analyze(self, image_bytes: bytes, prompt: str) -> VisionResult:
            if image_bytes == IMAGES[0]:
                return parse_vision_json('{"category": "faktura", "confidence": 0.5}')
            return super().analyze(image_bytes, prompt)

    photos = _write_photos(tmp_path, IMAGES[:2])
    summary = run_batch(None, BadJsonBackend(), photos, max_items=None, store=InMemoryStore())
    assert summary.errors == 1
    assert summary.ok == 1
    assert "ValidationError" in summary.failures[0][1]


def test_max_items_is_respected(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES)
    backend = FakeBackend()
    summary = run_batch(None, backend, photos, max_items=2, store=InMemoryStore())
    assert summary.examined == 2
    assert summary.ok == 2
    assert backend.call_count == 2


def test_max_items_zero_calls_nothing(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:2])
    backend = FakeBackend()
    summary = run_batch(None, backend, photos, max_items=0, store=InMemoryStore())
    assert summary.examined == 0
    assert backend.call_count == 0


def test_max_items_negative_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        run_batch(None, FakeBackend(), [], max_items=-1, store=InMemoryStore())


def test_record_without_sha256_or_id_is_skipped(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:2])
    no_hash = photos[0].model_copy(update={"sha256": None})
    no_id = photos[1].model_copy(update={"id": None})
    backend = FakeBackend()
    summary = run_batch(None, backend, [no_hash, no_id], max_items=None, store=InMemoryStore())
    assert summary.skipped == 2
    assert backend.call_count == 0


def test_backend_prompt_version_mismatch_rejected(tmp_path: Path) -> None:
    backend = FakeBackend()
    backend.prompt_version = "prompt-v0"
    with pytest.raises(ValueError):
        run_batch(None, backend, [], max_items=None, store=InMemoryStore())


def test_fixed_result_is_stored_with_fields(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:1])
    result = VisionResult(category=PhotoCategory.MEME, confidence=0.75, summary="mem", tags=["kot"])
    store = InMemoryStore()
    run_batch(None, FakeBackend(result=result), photos, max_items=None, store=store)
    saved = store.get(photos[0].sha256 or "", cache_model_key(FakeBackend()))
    assert isinstance(saved, PhotoAnalysis)
    assert saved.category is PhotoCategory.MEME
    assert saved.confidence == 0.75
    assert saved.tags == ["kot"]


def test_review_rule_and_reason_are_stored(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:3])
    other = VisionResult(
        category=PhotoCategory.OTHER,
        confidence=0.95,
        keep_hint=KeepHint.KEEP,
        confidence_reason="  kilka możliwych kategorii  ",
    )
    low = VisionResult(category=PhotoCategory.GIF, confidence=0.4, keep_hint=KeepHint.KEEP)
    high = VisionResult(category=PhotoCategory.RECEIPT, confidence=0.9, keep_hint=KeepHint.KEEP)
    store = InMemoryStore()

    results = iter([other, low, high])

    class SeqBackend(FakeBackend):
        def analyze(self, image_bytes: bytes, prompt: str) -> VisionResult:
            self.calls.append(image_bytes)
            return next(results)

    summary = run_batch(
        None, SeqBackend(), photos, max_items=None, store=store, review_threshold=0.7
    )
    assert summary.ok == 3

    key = cache_model_key(FakeBackend())
    saved_other = store.get(photos[0].sha256 or "", key)
    saved_low = store.get(photos[1].sha256 or "", key)
    saved_high = store.get(photos[2].sha256 or "", key)
    assert saved_other is not None and saved_low is not None and saved_high is not None
    assert saved_other.keep_hint is KeepHint.REVIEW
    assert saved_other.confidence_reason == "kilka możliwych kategorii"
    assert saved_low.keep_hint is KeepHint.REVIEW
    assert saved_low.confidence_reason is None
    assert saved_high.keep_hint is KeepHint.KEEP


def test_review_threshold_from_env_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLASSIFIER_REVIEW_CONFIDENCE", "0.9")
    photos = _write_photos(tmp_path, IMAGES[:1])
    store = InMemoryStore()
    # pewność 0.8 < 0.9 z env -> review, mimo że domyślny próg 0.7 by przepuścił
    result = VisionResult(category=PhotoCategory.MEME, confidence=0.8, keep_hint=KeepHint.KEEP)
    run_batch(None, FakeBackend(result=result), photos, max_items=None, store=store)
    saved = store.get(photos[0].sha256 or "", cache_model_key(FakeBackend()))
    assert saved is not None and saved.keep_hint is KeepHint.REVIEW


def test_cache_still_hits_for_same_key_with_review_fields(tmp_path: Path) -> None:
    photos = _write_photos(tmp_path, IMAGES[:1])
    store = InMemoryStore()
    result = VisionResult(category=PhotoCategory.OTHER, confidence=0.99, confidence_reason="x")
    run_batch(
        None, FakeBackend(result=result), photos, max_items=None, store=store, review_threshold=0.5
    )

    backend = FakeBackend(result=result)
    summary = run_batch(None, backend, photos, max_items=None, store=store, review_threshold=0.5)
    assert summary.cache_hits == 1
    assert backend.call_count == 0
