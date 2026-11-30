"""Schemat wyniku analizy VLM oraz parser odpowiedzi tekstowej modelu.

`VisionResult` to kontrakt wyjścia każdego backendu (T5b). Po walidacji mapuje się go
na `photo_core.PhotoAnalysis` w module `batch`. Błędy walidacji to `pydantic.ValidationError`.
"""

import re

from photo_core import KeepHint, PhotoCategory
from pydantic import BaseModel, Field, field_validator

MAX_TAGS = 20
MAX_TAG_LENGTH = 40
MAX_SUMMARY_LENGTH = 500
MAX_OCR_LENGTH = 2000
MAX_CONFIDENCE_REASON_LENGTH = 300  # zgodne z `photo_core.PhotoAnalysis.confidence_reason`

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


class VisionResult(BaseModel):
    """Ustrukturyzowany wynik analizy jednego zdjęcia.

    `keep_hint` z odpowiedzi modelu jest tylko sugestią. Ostateczną wartość ustala
    `review.decide_keep_hint` (kategoria `other` i niska pewność idą do przeglądu).
    """

    category: PhotoCategory
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_reason: str | None = None
    keep_hint: KeepHint = KeepHint.REVIEW
    summary: str = Field(default="", max_length=MAX_SUMMARY_LENGTH)
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)
    ocr_excerpt: str | None = Field(default=None, max_length=MAX_OCR_LENGTH)

    @field_validator("confidence_reason")
    @classmethod
    def _check_confidence_reason(cls, value: str | None) -> str | None:
        """Obcina spacje; pusty po obcięciu = `None`; zbyt długi tekst jest odrzucany."""
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if len(value) > MAX_CONFIDENCE_REASON_LENGTH:
            raise ValueError(
                f"confidence_reason może mieć najwyżej {MAX_CONFIDENCE_REASON_LENGTH} znaków"
            )
        return value

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, tags: list[str]) -> list[str]:
        cleaned: list[str] = []
        for tag in tags:
            stripped = tag.strip()
            if not stripped:
                raise ValueError("tag nie może być pusty")
            if len(stripped) > MAX_TAG_LENGTH:
                raise ValueError(f"tag dłuższy niż {MAX_TAG_LENGTH} znaków")
            cleaned.append(stripped)
        return list(dict.fromkeys(cleaned))  # bez duplikatów, zachowana kolejność


def extract_json_text(text: str) -> str:
    """Wyciąga kandydata na JSON z odpowiedzi modelu.

    Kolejność: blok ```json ... ``` (lub zwykły ```), potem fragment od pierwszej `{`
    do ostatniej `}`, a w ostateczności cały tekst.
    """
    fenced = _FENCE_RE.search(text)
    if fenced is not None:
        return fenced.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text.strip()


def parse_vision_json(text: str) -> VisionResult:
    """Parsuje i waliduje odpowiedź modelu. Zły JSON lub pola rzucają `ValidationError`."""
    return VisionResult.model_validate_json(extract_json_text(text))
