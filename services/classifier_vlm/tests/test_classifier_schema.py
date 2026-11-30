import pytest
from photo_classifier.prompts import PROMPT_VERSION, render_prompt
from photo_classifier.schema import VisionResult, parse_vision_json
from photo_core import KeepHint, PhotoCategory
from pydantic import ValidationError

VALID = {
    "category": "receipt",
    "confidence": 0.9,
    "keep_hint": "keep",
    "summary": "Paragon z marketu",
    "tags": ["paragon", "zakupy"],
    "ocr_excerpt": "SUMA 12,40",
}


def _result(**overrides: object) -> dict[str, object]:
    return {**VALID, **overrides}


# --- walidacja VisionResult -------------------------------------------------


def test_valid_result_maps_enums() -> None:
    res = VisionResult.model_validate(VALID)
    assert res.category is PhotoCategory.RECEIPT
    assert res.keep_hint is KeepHint.KEEP
    assert res.tags == ["paragon", "zakupy"]


def test_keep_hint_defaults_to_review_and_tags_to_empty() -> None:
    res = VisionResult(category=PhotoCategory.OTHER, confidence=0.1)
    assert res.keep_hint is KeepHint.REVIEW
    assert res.tags == []
    assert res.summary == ""
    assert res.ocr_excerpt is None


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_confidence_out_of_range_rejected(confidence: float) -> None:
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(confidence=confidence))


@pytest.mark.parametrize("confidence", [0.0, 1.0])
def test_confidence_bounds_accepted(confidence: float) -> None:
    assert VisionResult.model_validate(_result(confidence=confidence)).confidence == confidence


def test_summary_max_500_chars() -> None:
    assert VisionResult.model_validate(_result(summary="a" * 500)).summary == "a" * 500
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(summary="a" * 501))


def test_max_20_tags() -> None:
    tags = [f"t{i}" for i in range(20)]
    assert len(VisionResult.model_validate(_result(tags=tags)).tags) == 20
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(tags=[f"t{i}" for i in range(21)]))


def test_empty_tags_list_is_valid() -> None:
    assert VisionResult.model_validate(_result(tags=[])).tags == []


def test_blank_tag_rejected() -> None:
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(tags=["ok", "   "]))


def test_tags_are_stripped_and_deduplicated() -> None:
    res = VisionResult.model_validate(_result(tags=[" a ", "b", "a"]))
    assert res.tags == ["a", "b"]


def test_too_long_tag_rejected() -> None:
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(tags=["x" * 41]))


def test_unknown_category_rejected() -> None:
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(category="faktura_vat"))


def test_unknown_keep_hint_rejected() -> None:
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(keep_hint="delete"))


def test_ocr_excerpt_max_length() -> None:
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(ocr_excerpt="x" * 2001))


# --- parse_vision_json ------------------------------------------------------


def test_parse_clean_json() -> None:
    import json

    res = parse_vision_json(json.dumps(VALID))
    assert res.category is PhotoCategory.RECEIPT


def test_parse_json_fenced_block() -> None:
    import json

    text = "```json\n" + json.dumps(VALID, ensure_ascii=False) + "\n```"
    assert parse_vision_json(text).summary == "Paragon z marketu"


def test_parse_plain_fence_without_language() -> None:
    import json

    text = "```\n" + json.dumps(VALID) + "\n```"
    assert parse_vision_json(text).confidence == 0.9


def test_parse_json_with_surrounding_prose() -> None:
    import json

    text = "Oto wynik:\n" + json.dumps(VALID) + "\nKoniec."
    assert parse_vision_json(text).category is PhotoCategory.RECEIPT


def test_parse_invalid_json_raises_validation_error() -> None:
    with pytest.raises(ValidationError):
        parse_vision_json("to nie jest json {")


def test_parse_no_json_raises_validation_error() -> None:
    with pytest.raises(ValidationError):
        parse_vision_json("Nie mogę odpowiedzieć.")


def test_parse_invalid_field_raises_validation_error() -> None:
    import json

    with pytest.raises(ValidationError):
        parse_vision_json(json.dumps(_result(confidence=2.0)))


def test_parse_missing_required_field_raises_validation_error() -> None:
    with pytest.raises(ValidationError):
        parse_vision_json('{"confidence": 0.5}')


# --- prompt -----------------------------------------------------------------


def test_prompt_lists_all_categories_and_version_constant() -> None:
    prompt = render_prompt()
    for cat in PhotoCategory:
        assert cat.value in prompt
    assert PROMPT_VERSION.startswith("prompt-v")
    assert "{" not in prompt  # wszystkie placeholdery podstawione


# --- confidence_reason (prompt-v2) ------------------------------------------


def test_confidence_reason_defaults_to_none() -> None:
    assert VisionResult.model_validate(VALID).confidence_reason is None


def test_confidence_reason_is_stripped() -> None:
    res = VisionResult.model_validate(_result(confidence_reason="  rozmycie tła  "))
    assert res.confidence_reason == "rozmycie tła"


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_confidence_reason_becomes_none(value: str) -> None:
    assert VisionResult.model_validate(_result(confidence_reason=value)).confidence_reason is None


def test_confidence_reason_max_300_chars_after_strip() -> None:
    assert VisionResult.model_validate(_result(confidence_reason="a" * 300)).confidence_reason == (
        "a" * 300
    )
    assert VisionResult.model_validate(
        _result(confidence_reason="  " + "a" * 300 + "  ")
    ).confidence_reason == ("a" * 300)
    with pytest.raises(ValidationError):
        VisionResult.model_validate(_result(confidence_reason="a" * 301))


def test_prompt_v2_requires_confidence_reason_and_drops_other_low_confidence_rule() -> None:
    assert PROMPT_VERSION == "prompt-v2"
    prompt = render_prompt()
    assert '"confidence_reason"' in prompt
    assert "wymagane" in prompt
    assert "niskiej pewności" not in prompt
    assert '"other"' in prompt
