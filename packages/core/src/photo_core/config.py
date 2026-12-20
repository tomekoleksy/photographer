"""Konfiguracja ze zmiennych środowiskowych i pliku `.env` (pydantic-settings).

Zmienne:
- `PHOTO_DB_URL` (wymagane), np. `postgresql://photo:...@localhost:5432/photos`.
- `OLLAMA_HOST` (opcjonalne), np. `http://localhost:11434`.
- `PHOTO_LIBRARY_ROOT` (opcjonalne), korzeń biblioteki NA TEJ MASZYNIE, np. `/Volumes/photo/test`.
  Nie trafia do bazy: baza zna tylko ścieżki względne.
- `PHOTO_LIBRARY_NAME` (domyślnie `default`), nazwa biblioteki w bazie.
- `PHOTO_CACHE_DIR` (domyślnie `~/Library/Caches/photo-pipeline`), miniatury; można skasować.
- `PHOTO_TRASH_DIR` (domyślnie `_kosz`), nazwa katalogu kosza bezpośrednio w korzeniu biblioteki.

Plik `.env` jest czytany z bieżącego katalogu. Pozostałe klucze z `.env`
(np. `POSTGRES_*` dla kontenera) są ignorowane.
"""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DB_URL_PREFIXES: tuple[str, ...] = ("postgresql://", "postgres://")
DB_URL_ERROR = "PHOTO_DB_URL musi zaczynać się od postgresql:// lub postgres://"


def check_db_url(value: str) -> str:
    """Sprawdza schemat adresu bazy. Rzuca `ValueError` z czytelnym komunikatem."""
    if not value.startswith(DB_URL_PREFIXES):
        raise ValueError(DB_URL_ERROR)
    return value


class CoreSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    photo_db_url: str = Field(description="Adres PostgreSQL (zmienna PHOTO_DB_URL)")
    ollama_host: str | None = Field(default=None, description="Adres Ollamy (OLLAMA_HOST)")
    photo_library_root: Path | None = Field(default=None, description="Korzeń biblioteki")
    photo_library_name: str = Field(default="default", min_length=1)
    photo_cache_dir: Path = Path.home() / "Library/Caches/photo-pipeline"
    photo_trash_dir: str = Field(default="_kosz", min_length=1)

    @field_validator("photo_db_url")
    @classmethod
    def _check_scheme(cls, value: str) -> str:
        return check_db_url(value)

    @field_validator("photo_library_root")
    @classmethod
    def _root_absolute(cls, value: Path | None) -> Path | None:
        if value is not None and not value.is_absolute():
            raise ValueError("PHOTO_LIBRARY_ROOT musi być ścieżką bezwzględną")
        return value

    @field_validator("photo_trash_dir")
    @classmethod
    def _trash_is_plain_name(cls, value: str) -> str:
        # Kosz musi leżeć w korzeniu, na tym samym udziale: inaczej `rename` nie jest atomowy.
        if value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError("PHOTO_TRASH_DIR musi być samą nazwą katalogu, bez ukośników")
        return value


def load_settings() -> CoreSettings:
    """Ładuje konfigurację z env i `.env`. Rzuca `ValidationError`, gdy brakuje `PHOTO_DB_URL`."""
    return CoreSettings()
