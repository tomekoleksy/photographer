from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from photo_core import (
    DuplicateGroup,
    DuplicatePair,
    EmbeddingRecord,
    KeepHint,
    PhotoAnalysis,
    PhotoCategory,
    PhotoRecord,
    ProcessingStatus,
)
from photo_core.enums import STATUS_VALUES
from pydantic import ValidationError

SHA = "a" * 64
MTIME = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)


def _photo(**overrides: object) -> PhotoRecord:
    data: dict[str, object] = {"path": "/zdjecia/a.jpg", "size_bytes": 10, "mtime": MTIME}
    data.update(overrides)
    return PhotoRecord(**data)  # type: ignore[arg-type]


# --- enumy -----------------------------------------------------------------


def test_processing_status_values_are_fixed() -> None:
    assert [s.value for s in ProcessingStatus] == ["scanned", "embedded", "analyzed", "error"]
    assert STATUS_VALUES == ("scanned", "embedded", "analyzed", "error")
    assert ProcessingStatus("error") is ProcessingStatus.ERROR


def test_enums_are_str_enums() -> None:
    assert isinstance(ProcessingStatus.SCANNED, str)
    assert ProcessingStatus.SCANNED == "scanned"
    assert PhotoCategory.RECEIPT == "receipt"
    assert KeepHint.REVIEW == "review"


def test_category_list_contains_documented_values() -> None:
    expected = {
        "receipt",
        "greeting_card",
        "gif",
        "screenshot",
        "uniform",
        "blurred",
        "meme",
        "document",
        "other",
    }
    assert {c.value for c in PhotoCategory} == expected


def test_unknown_status_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _photo(status="gotowe")


# --- PhotoRecord ------------------------------------------------------------


def test_photo_record_defaults() -> None:
    photo = _photo()
    assert photo.status is ProcessingStatus.SCANNED
    assert photo.is_animated is False
    assert photo.origin_hints == []
    assert photo.sha256 is None and photo.phash is None and photo.error is None


def test_photo_record_accepts_path_object(tmp_path: Path) -> None:
    photo = _photo(path=tmp_path / "x.png")
    assert photo.path == str(tmp_path / "x.png")


def test_photo_record_rejects_bad_sha256() -> None:
    with pytest.raises(ValidationError):
        _photo(sha256="ABC")
    with pytest.raises(ValidationError):
        _photo(sha256="g" * 64)


def test_photo_record_accepts_valid_sha256_and_hashes() -> None:
    photo = _photo(sha256=SHA, phash="ffff0000aaaa5555", dhash="0123")
    assert photo.sha256 == SHA


def test_photo_record_rejects_non_hex_phash() -> None:
    with pytest.raises(ValidationError):
        _photo(phash="xyz")


def test_photo_record_requires_timezone_aware_mtime() -> None:
    with pytest.raises(ValidationError):
        _photo(mtime=datetime(2024, 5, 1, 12, 0))


def test_photo_record_rejects_negative_size() -> None:
    with pytest.raises(ValidationError):
        _photo(size_bytes=-1)


def test_photo_record_rejects_empty_path() -> None:
    with pytest.raises(ValidationError):
        _photo(path="")


def test_photo_record_keeps_non_utc_offset() -> None:
    tz = timezone(timedelta(hours=2))
    photo = _photo(mtime=datetime(2024, 5, 1, 14, 0, tzinfo=tz))
    assert photo.mtime.utcoffset() == timedelta(hours=2)


# --- PhotoAnalysis ----------------------------------------------------------


def test_photo_analysis_valid() -> None:
    analysis = PhotoAnalysis(
        sha256=SHA,
        model="llava:13b@prompt-v1",
        category=PhotoCategory.RECEIPT,
        confidence=0.9,
        keep_hint=KeepHint.KEEP,
        tags=["paragon"],
    )
    assert analysis.category is PhotoCategory.RECEIPT
    assert analysis.analyzed_at.tzinfo is not None
    assert analysis.summary == ""


@pytest.mark.parametrize("confidence", [-0.1, 1.5])
def test_photo_analysis_confidence_range(confidence: float) -> None:
    with pytest.raises(ValidationError):
        PhotoAnalysis(sha256=SHA, model="m", category=PhotoCategory.OTHER, confidence=confidence)


def test_photo_analysis_rejects_unknown_category() -> None:
    with pytest.raises(ValidationError):
        PhotoAnalysis(sha256=SHA, model="m", category="kot", confidence=0.5)


def test_photo_analysis_rejects_empty_model() -> None:
    with pytest.raises(ValidationError):
        PhotoAnalysis(sha256=SHA, model="", category=PhotoCategory.OTHER, confidence=0.5)


# --- EmbeddingRecord --------------------------------------------------------


def test_embedding_record_valid() -> None:
    rec = EmbeddingRecord(photo_id=1, vector=[0.1, 0.2, 0.3], model_name="clip-test", dim=3)
    assert rec.dim == 3
    assert rec.model_name == "clip-test"


def test_embedding_record_dim_must_match_vector() -> None:
    with pytest.raises(ValidationError):
        EmbeddingRecord(photo_id=1, vector=[0.1, 0.2], model_name="m", dim=3)


def test_embedding_record_rejects_empty_vector() -> None:
    with pytest.raises(ValidationError):
        EmbeddingRecord(photo_id=1, vector=[], model_name="m", dim=1)


# --- raporty ----------------------------------------------------------------


def test_duplicate_group_paths_and_min_size() -> None:
    a = _photo(id=1, path="/a.jpg", sha256=SHA)
    b = _photo(id=2, path="/b.jpg", sha256=SHA)
    group = DuplicateGroup(sha256=SHA, size_bytes=10, photos=[a, b])
    assert group.paths == ["/a.jpg", "/b.jpg"]

    with pytest.raises(ValidationError):
        DuplicateGroup(sha256=SHA, size_bytes=10, photos=[a])


def test_duplicate_pair_distance_non_negative() -> None:
    pair = DuplicatePair(
        left_id=1, right_id=2, left_path="/a.jpg", right_path="/b.jpg", hamming_distance=3
    )
    assert pair.hamming_distance == 3
    with pytest.raises(ValidationError):
        DuplicatePair(
            left_id=1, right_id=2, left_path="/a.jpg", right_path="/b.jpg", hamming_distance=-1
        )


# --- PhotoAnalysis.confidence_reason ----------------------------------------


def test_confidence_reason_defaults_to_none() -> None:
    analysis = PhotoAnalysis(sha256=SHA, model="m", category=PhotoCategory.OTHER, confidence=0.5)
    assert analysis.confidence_reason is None


def test_confidence_reason_is_stripped() -> None:
    analysis = PhotoAnalysis(
        sha256=SHA,
        model="m",
        category=PhotoCategory.OTHER,
        confidence=0.5,
        confidence_reason="  logo sklepu i kwota widoczne  \n",
    )
    assert analysis.confidence_reason == "logo sklepu i kwota widoczne"


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_confidence_reason_blank_becomes_none(blank: str) -> None:
    analysis = PhotoAnalysis(
        sha256=SHA,
        model="m",
        category=PhotoCategory.OTHER,
        confidence=0.5,
        confidence_reason=blank,
    )
    assert analysis.confidence_reason is None


def test_confidence_reason_max_length_accepted() -> None:
    reason = "x" * 300
    analysis = PhotoAnalysis(
        sha256=SHA,
        model="m",
        category=PhotoCategory.OTHER,
        confidence=0.5,
        confidence_reason=reason,
    )
    assert analysis.confidence_reason == reason


def test_confidence_reason_over_max_length_rejected() -> None:
    with pytest.raises(ValidationError):
        PhotoAnalysis(
            sha256=SHA,
            model="m",
            category=PhotoCategory.OTHER,
            confidence=0.5,
            confidence_reason="x" * 301,
        )


def test_confidence_reason_length_checked_after_strip() -> None:
    analysis = PhotoAnalysis(
        sha256=SHA,
        model="m",
        category=PhotoCategory.OTHER,
        confidence=0.5,
        confidence_reason="  " + "x" * 300 + "  ",
    )
    assert len(analysis.confidence_reason or "") == 300


def test_confidence_reason_does_not_change_keep_hint_and_category() -> None:
    analysis = PhotoAnalysis(
        sha256=SHA,
        model="m",
        category=PhotoCategory.RECEIPT,
        confidence=0.9,
        confidence_reason="paragon",
    )
    assert analysis.category is PhotoCategory.RECEIPT
    assert analysis.keep_hint is KeepHint.REVIEW
