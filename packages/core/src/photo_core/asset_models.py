"""Modele zasobów (v3): jedno zdjęcie to zasób złożony z jednego lub wielu plików."""

from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from photo_core.enums import AssetState, FileRole, OperationState
from photo_core.models import _HEX_RE, _SHA256_RE
from photo_core.paths import check_rel_path

# Który plik pokazać jako podgląd: od najtańszego w dekodowaniu.
_PREVIEW_ORDER = (FileRole.JPEG, FileRole.IMAGE, FileRole.HEIC, FileRole.RAW)


class AssetFile(BaseModel):
    """Pojedynczy plik zasobu. `rel_path` to bieżące położenie, także gdy plik jest w koszu.

    `sha256` dotyczy całego pliku i służy do kontroli przy przenoszeniu. `content_hash` pomija
    tagi (XMP, IPTC) i służy do porównywania duplikatów.
    """

    id: int | None = None
    asset_id: int | None = None
    rel_path: str
    role: FileRole
    size_bytes: int = Field(ge=0)
    mtime: datetime
    sha256: str | None = None
    content_hash: str | None = None
    phash: str | None = None
    dhash: str | None = None
    width: int | None = Field(default=None, ge=0)
    height: int | None = Field(default=None, ge=0)
    is_animated: bool = False
    brightness: float | None = None
    contrast: float | None = None
    sharpness: float | None = None
    origin_hints: list[str] = Field(default_factory=list)
    error: str | None = None

    @field_validator("rel_path")
    @classmethod
    def _check_rel_path(cls, value: str) -> str:
        return check_rel_path(value)

    @field_validator("sha256", "content_hash")
    @classmethod
    def _check_sha256(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256_RE.match(value):
            raise ValueError("sha256 i content_hash muszą mieć 64 znaki hex małymi literami")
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

    @property
    def is_tag_file(self) -> bool:
        """Sidecar XMP (tagi, opisy): przenosi się z zasobem, ale nie odróżnia duplikatów."""
        return self.rel_path.lower().endswith(".xmp")


class Asset(BaseModel):
    """Logiczne zdjęcie: np. RAF + JPG albo HEIC + MOV."""

    id: int
    library_id: int
    group_key: str
    state: AssetState
    files: list[AssetFile] = Field(min_length=1)

    @property
    def size_bytes(self) -> int:
        return sum(f.size_bytes for f in self.files)

    @property
    def preview_file(self) -> AssetFile | None:
        """Plik do podglądu, albo `None`, gdy zasób nie ma obrazu."""
        images = [f for f in self.files if f.role in _PREVIEW_ORDER]
        return min(images, key=lambda f: _PREVIEW_ORDER.index(f.role), default=None)


class ExactDuplicateGroup(BaseModel):
    """Zasoby o tej samej zawartości.

    `complete` mają wszystkie pliki grupy, więc każdy z nich może zostać zachowany.
    `partial` mają tylko część (np. sam JPG przy parze RAF+JPG). Można je przenieść do kosza, ale
    po zachowaniu wyłącznie `partial` zginęłyby dane. W grupie musi zostać choć jeden `complete`.
    """

    complete: list[Asset] = Field(min_length=1)
    partial: list[Asset] = Field(default_factory=list)

    @model_validator(mode="after")
    def _at_least_two(self) -> Self:
        if len(self.complete) + len(self.partial) < 2:
            raise ValueError("grupa duplikatów musi mieć co najmniej dwa zasoby")
        return self

    @property
    def assets(self) -> list[Asset]:
        return [*self.complete, *self.partial]


class FileOperation(BaseModel):
    """Wpis dziennika: przeniesienie jednego pliku do kosza i ewentualne cofnięcie."""

    id: int
    batch_id: UUID
    asset_id: int
    asset_file_id: int
    src_path: str
    dst_path: str
    sha256: str
    reason: str
    state: OperationState
    error: str | None = None
    created_at: datetime
    updated_at: datetime
