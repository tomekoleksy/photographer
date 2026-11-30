"""Konfiguracja embeddingów ze zmiennych środowiskowych i pliku `.env` (pydantic-settings).

Zmienne:
- `PHOTO_EMBED_MODEL`: nazwa modelu zapisywana w bazie, np. `openclip:ViT-B-32/laion2b_s34b_b79k`.
- `PHOTO_EMBED_BATCH_SIZE`: rozmiar batcha (domyślnie 32).
- `PHOTO_EMBED_DEVICE`: `auto` (mps, jeśli dostępne, inaczej cpu), `mps` albo `cpu`.

Klucze z `PHOTO_DB_URL` czyta `photo_core` (ten sam plik `.env`).
"""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MODEL = "openclip:ViT-B-32/laion2b_s34b_b79k"


class EmbedSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    photo_embed_model: str = Field(default=DEFAULT_MODEL, min_length=1)
    photo_embed_batch_size: int = Field(default=32, ge=1)
    photo_embed_device: Literal["auto", "mps", "cpu"] = "auto"


def load_embed_settings() -> EmbedSettings:
    return EmbedSettings()
