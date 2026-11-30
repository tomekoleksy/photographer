"""Modele pydantic v2 opisujące rekordy, wyniki analiz i raporty.

Modele są kontraktem między modułami (T2–T5). Pola odpowiadają kolumnom z
`migrations/001_init.sql`. Zasada: każde pole opcjonalne jest `None`, dopóki etap,
który je liczy, się nie wykonał (np. wymiary dla uszkodzonego pliku).
"""

import os
import re
from datetime import UTC, datetime
from typing import Annotated, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from photo_core.enums import KeepHint, PhotoCategory, ProcessingStatus

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX_RE = re.compile(r"^[0-9a-f]+$")


def _path_to_str(value: object) -> object:
    """Pozwala przekazać `pathlib.Path` tam, gdzie kontrakt wymaga `str`."""
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    return value


PathStr = Annotated[str, BeforeValidator(_path_to_str)]


CONFIDENCE_REASON_MAX_LEN = 300
"""Limit znaków `PhotoAnalysis.confidence_reason` (zgodny z CHECK w migracji 002)."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


class PhotoRecord(BaseModel):
    """Rekord pojedynczego pliku zdjęcia (tabela `photos`).

    `path` jest kluczem naturalnym (unikalnym). `id`, `created_at` i `updated_at`
    nadaje baza; przy zapisie są ignorowane, a przy odczycie wypełnione.
    """

    id: int | None = None
    path: PathStr
    sha256: str | None = None
    phash: str | None = None
    dhash: str | None = None
    size_bytes: int = Field(ge=0)
    mtime: datetime
    width: int | None = Field(default=None, ge=0)
    height: int | None = Field(default=None, ge=0)
    is_animated: bool = False
    brightness: float | None = None
    contrast: float | None = None
    sharpness: float | None = None
    origin_hints: list[str] = Field(default_factory=list)
    status: ProcessingStatus = ProcessingStatus.SCANNED
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("path")
    @classmethod
    def _path_not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("path nie może być pusty")
        return value

    @field_validator("sha256")
    @classmethod
    def _check_sha256(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256_RE.match(value):
            raise ValueError("sha256 musi mieć 64 znaki hex małymi literami")
        return value

    @field_validator("phash", "dhash")
    @classmethod
    def _check_hash_hex(cls, value: str | None) -> str | None:
        if value is not None and not _HEX_RE.match(value):
            raise ValueError("hash percepcyjny musi być zapisany w hex (małe litery)")
        return value

    @field_validator("mtime")
    @classmethod
    def _mtime_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("mtime musi zawierać strefę czasową")
        return value


class PhotoAnalysis(BaseModel):
    """Wynik analizy VLM dla pliku (tabela `photo_analysis`).

    Cache jest po `(sha256, model)`: ten sam plik nie jest analizowany ponownie tym
    samym modelem. `model` powinien zawierać wersję promptu, np. `"llava:13b@prompt-v1"`.
    Identyfikator zdjęcia (`photo_id`) podaje się osobno przy zapisie (`upsert_analysis`).
    """

    sha256: str
    model: str = Field(min_length=1)
    category: PhotoCategory
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_reason: str | None = None
    keep_hint: KeepHint = KeepHint.REVIEW
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    ocr_excerpt: str | None = None
    analyzed_at: datetime = Field(default_factory=_utc_now)

    @field_validator("sha256")
    @classmethod
    def _check_sha256(cls, value: str) -> str:
        if not _SHA256_RE.match(value):
            raise ValueError("sha256 musi mieć 64 znaki hex małymi literami")
        return value

    @field_validator("confidence_reason")
    @classmethod
    def _check_confidence_reason(cls, value: str | None) -> str | None:
        """Obcina spacje; pusty tekst po obcięciu traktuje jak brak (`None`).

        Zbyt długi tekst jest odrzucany, a nie obcinany po cichu.
        """
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if len(value) > CONFIDENCE_REASON_MAX_LEN:
            raise ValueError(
                f"confidence_reason może mieć najwyżej {CONFIDENCE_REASON_MAX_LEN} znaków"
            )
        return value

    @field_validator("analyzed_at")
    @classmethod
    def _analyzed_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("analyzed_at musi zawierać strefę czasową")
        return value


class EmbeddingRecord(BaseModel):
    """Wektor cech obrazu (tabela `photo_embeddings`).

    Klucz to `(photo_id, model_name)`: zmiana modelu tworzy nowy wiersz, a nie
    nadpisuje stary. `dim` musi być równe długości `vector`.
    """

    # Pole `model_name` zaczyna się od `model_`, wyłączamy ostrzeżenie pydantic.
    model_config = ConfigDict(protected_namespaces=())

    photo_id: int
    vector: list[float] = Field(min_length=1)
    model_name: str = Field(min_length=1)
    dim: int = Field(ge=1)
    created_at: datetime | None = None

    @model_validator(mode="after")
    def _dim_matches_vector(self) -> Self:
        if len(self.vector) != self.dim:
            raise ValueError(
                f"dim={self.dim} nie zgadza się z długością wektora {len(self.vector)}"
            )
        return self


class DuplicateGroup(BaseModel):
    """Grupa identycznych plików: ten sam `sha256` (raport z `list_sha256_groups`)."""

    sha256: str
    size_bytes: int = Field(ge=0)
    photos: list[PhotoRecord] = Field(min_length=2)

    @property
    def paths(self) -> list[str]:
        return [p.path for p in self.photos]


class DuplicatePair(BaseModel):
    """Para bliskich kopii wg `phash`/`dhash` (wyliczana w warstwie raportów, nie w bazie)."""

    left_id: int
    right_id: int
    left_path: str
    right_path: str
    hamming_distance: int = Field(ge=0)
