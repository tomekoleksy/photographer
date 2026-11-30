from pathlib import Path

import pytest
from photo_classifier.config import (
    DEFAULT_REVIEW_CONFIDENCE_THRESHOLD,
    ClassifierSettings,
    load_classifier_settings,
)
from photo_classifier.review import decide_keep_hint
from photo_classifier.schema import VisionResult
from photo_core import KeepHint, PhotoCategory
from pydantic import ValidationError

THRESHOLD = 0.7


def _vr(
    category: PhotoCategory, confidence: float, keep_hint: KeepHint | None = None
) -> VisionResult:
    data: dict[str, object] = {"category": category, "confidence": confidence}
    if keep_hint is not None:
        data["keep_hint"] = keep_hint
    return VisionResult.model_validate(data)


def test_other_with_high_confidence_still_goes_to_review() -> None:
    assert decide_keep_hint(_vr(PhotoCategory.OTHER, 0.95, KeepHint.KEEP), THRESHOLD) is (
        KeepHint.REVIEW
    )


def test_other_with_low_confidence_goes_to_review() -> None:
    assert decide_keep_hint(_vr(PhotoCategory.OTHER, 0.2, KeepHint.KEEP), THRESHOLD) is (
        KeepHint.REVIEW
    )


def test_regular_category_high_confidence_keeps_model_hint() -> None:
    res = _vr(PhotoCategory.RECEIPT, 0.9, KeepHint.DISCARD)
    assert decide_keep_hint(res, THRESHOLD) is KeepHint.DISCARD


def test_regular_category_high_confidence_without_model_hint_is_keep() -> None:
    res = _vr(PhotoCategory.MEME, 0.9)  # keep_hint nie podany przez model
    assert "keep_hint" not in res.model_fields_set
    assert decide_keep_hint(res, THRESHOLD) is KeepHint.KEEP


def test_regular_category_low_confidence_goes_to_review() -> None:
    assert decide_keep_hint(_vr(PhotoCategory.GIF, 0.3, KeepHint.KEEP), THRESHOLD) is (
        KeepHint.REVIEW
    )


def test_threshold_boundary_equal_is_not_review_below_is_review() -> None:
    at_threshold = _vr(PhotoCategory.SCREENSHOT, 0.7, KeepHint.KEEP)
    just_below = _vr(PhotoCategory.SCREENSHOT, 0.6999, KeepHint.KEEP)
    assert decide_keep_hint(at_threshold, 0.7) is KeepHint.KEEP
    assert decide_keep_hint(just_below, 0.7) is KeepHint.REVIEW


def test_default_threshold_is_0_7() -> None:
    assert DEFAULT_REVIEW_CONFIDENCE_THRESHOLD == 0.7
    assert ClassifierSettings(_env_file=None).review_confidence_threshold == 0.7


def test_threshold_read_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CLASSIFIER_REVIEW_CONFIDENCE", "0.85")
    monkeypatch.chdir(tmp_path)  # bez .env z katalogu projektu
    assert load_classifier_settings().review_confidence_threshold == 0.85


def test_threshold_out_of_range_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLASSIFIER_REVIEW_CONFIDENCE", "1.5")
    with pytest.raises(ValidationError):
        ClassifierSettings(_env_file=None)
