"""Wspólny rdzeń pipeline'u zdjęć: modele, enumy, konfiguracja, migracje i repozytorium.

Opis publicznego API i semantyki: `packages/core/CONTRACT.md`.
"""

from photo_core.asset_models import Asset, AssetFile, ExactDuplicateGroup, FileOperation
from photo_core.asset_repository import (
    AssetBusyError,
    OperationStateError,
    begin_restore,
    begin_trash,
    ensure_library,
    fail_operation,
    finish_operation,
    get_asset,
    group_exact_duplicates,
    list_active_assets,
    list_assets_in_transit,
    list_exact_duplicates,
    list_operations,
    list_unfinished_operations,
    mark_files_missing,
    upsert_asset,
)
from photo_core.config import CoreSettings, load_settings
from photo_core.db import connect, make_engine, transaction
from photo_core.enums import (
    AssetState,
    FileRole,
    KeepHint,
    OperationState,
    PhotoCategory,
    ProcessingStatus,
)
from photo_core.migrate import apply_migrations, list_migrations
from photo_core.models import (
    DuplicateGroup,
    DuplicatePair,
    EmbeddingRecord,
    PhotoAnalysis,
    PhotoRecord,
)
from photo_core.paths import (
    PathOutsideLibraryError,
    check_rel_path,
    resolve_in_library,
    to_relative,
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
    "Asset",
    "AssetBusyError",
    "AssetFile",
    "AssetState",
    "ExactDuplicateGroup",
    "FileOperation",
    "FileRole",
    "OperationState",
    "OperationStateError",
    "PathOutsideLibraryError",
    "begin_restore",
    "begin_trash",
    "check_rel_path",
    "ensure_library",
    "fail_operation",
    "finish_operation",
    "get_asset",
    "group_exact_duplicates",
    "list_active_assets",
    "list_assets_in_transit",
    "mark_files_missing",
    "list_exact_duplicates",
    "list_operations",
    "list_unfinished_operations",
    "resolve_in_library",
    "to_relative",
    "upsert_asset",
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
