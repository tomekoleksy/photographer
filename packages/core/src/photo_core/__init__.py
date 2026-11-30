"""Wspólny rdzeń pipeline'u zdjęć: modele, enumy, konfiguracja, migracje i repozytorium.

Opis publicznego API i semantyki: `packages/core/CONTRACT.md`.
"""

from photo_core.config import CoreSettings, load_settings
from photo_core.db import connect, make_engine, transaction
from photo_core.enums import KeepHint, PhotoCategory, ProcessingStatus
from photo_core.migrate import apply_migrations, list_migrations
from photo_core.models import (
    DuplicateGroup,
    DuplicatePair,
    EmbeddingRecord,
    PhotoAnalysis,
    PhotoRecord,
)
from photo_core.repository import (
    get_analysis,
    get_embedding,
    get_photo_by_path,
    get_photos_by_sha256,
    list_analyses_for_photos,
    list_photos_by_status,
    list_photos_without_embedding,
    list_sha256_groups,
    update_status,
    upsert_analysis,
    upsert_embedding,
    upsert_photo,
)

__version__ = "0.0.0"

__all__ = [
    "CoreSettings",
    "DuplicateGroup",
    "DuplicatePair",
    "EmbeddingRecord",
    "KeepHint",
    "PhotoAnalysis",
    "PhotoCategory",
    "PhotoRecord",
    "ProcessingStatus",
    "__version__",
    "apply_migrations",
    "connect",
    "get_analysis",
    "get_embedding",
    "get_photo_by_path",
    "get_photos_by_sha256",
    "list_analyses_for_photos",
    "list_migrations",
    "list_photos_by_status",
    "list_photos_without_embedding",
    "list_sha256_groups",
    "transaction",
    "load_settings",
    "make_engine",
    "update_status",
    "upsert_analysis",
    "upsert_embedding",
    "upsert_photo",
]
