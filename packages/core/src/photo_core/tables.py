"""Definicje tabel SQLAlchemy Core.

`photos`, `photo_embeddings`, `photo_analysis` to model v2 (jeden rekord na plik).
`libraries`, `assets`, `asset_files`, `file_operations` to model v3 (zasób z wieloma plikami).

Źródłem prawdy o schemacie są rewizje Alembic w `migrations/versions/`. Ten moduł opisuje te
same kolumny, typy, CHECK-i, indeksy i klucze obce, żeby zapytania Core były typowane.
Zmiana schematu = nowa rewizja Alembic oraz odpowiednia zmiana tutaj. Test
`test_metadata_matches_migrated_schema` porównuje oba źródła.
"""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)

metadata = MetaData()

_TIMESTAMPTZ = DateTime(timezone=True)

photos = Table(
    "photos",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("path", Text, nullable=False),
    Column("sha256", Text),
    Column("phash", Text),
    Column("dhash", Text),
    Column("size_bytes", BigInteger, nullable=False),
    Column("mtime", _TIMESTAMPTZ, nullable=False),
    Column("width", Integer),
    Column("height", Integer),
    Column("is_animated", Boolean, nullable=False, server_default=false()),
    Column("brightness", Float),
    Column("contrast", Float),
    Column("sharpness", Float),
    Column("origin_hints", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("status", Text, nullable=False, server_default=text("'scanned'")),
    Column("error", Text),
    Column("created_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    Column("updated_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    UniqueConstraint("path", name="photos_path_key"),
    CheckConstraint("size_bytes >= 0", name="photos_size_bytes_check"),
    CheckConstraint("width >= 0", name="photos_width_check"),
    CheckConstraint("height >= 0", name="photos_height_check"),
    CheckConstraint(
        "status IN ('scanned', 'embedded', 'analyzed', 'error')", name="photos_status_check"
    ),
    Index("idx_photos_sha256", "sha256"),
    Index("idx_photos_phash", "phash"),
    Index("idx_photos_status", "status"),
)

photo_embeddings = Table(
    "photo_embeddings",
    metadata,
    Column(
        "photo_id",
        BigInteger,
        ForeignKey("photos.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("model_name", Text, primary_key=True),
    Column("dim", Integer, nullable=False),
    # double precision[] (bez pgvector); ARRAY(Float) w SQLAlchemy renderuje się jako FLOAT[]
    Column("vector", ARRAY(Float), nullable=False),
    Column("created_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    CheckConstraint("dim > 0", name="photo_embeddings_dim_check"),
    CheckConstraint("cardinality(vector) = dim", name="photo_embeddings_check"),
)

photo_analysis = Table(
    "photo_analysis",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "photo_id",
        BigInteger,
        ForeignKey("photos.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("sha256", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("category", Text, nullable=False),
    Column("confidence", Float, nullable=False),
    Column("confidence_reason", Text),  # migracja 002
    Column("keep_hint", Text, nullable=False),
    Column("summary", Text, nullable=False, server_default=text("''")),
    Column("tags", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("ocr_excerpt", Text),
    Column("analyzed_at", _TIMESTAMPTZ, nullable=False),
    # cache: ten sam plik (sha256) tym samym modelem nie jest analizowany ponownie
    UniqueConstraint("sha256", "model", name="uq_photo_analysis_sha256_model"),
    CheckConstraint("confidence BETWEEN 0 AND 1", name="photo_analysis_confidence_check"),
    CheckConstraint(
        "keep_hint IN ('keep', 'review', 'discard')", name="photo_analysis_keep_hint_check"
    ),
    CheckConstraint(
        "confidence_reason IS NULL OR char_length(confidence_reason) <= 300",
        name="ck_photo_analysis_confidence_reason_len",
    ),
    Index("idx_photo_analysis_photo_id", "photo_id"),
)

libraries = Table(
    "libraries",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("name", Text, nullable=False),
    Column("created_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    UniqueConstraint("name", name="uq_libraries_name"),
)

assets = Table(
    "assets",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("library_id", BigInteger, ForeignKey("libraries.id"), nullable=False),
    Column("group_key", Text, nullable=False),
    Column("state", Text, nullable=False, server_default=text("'active'")),
    Column("created_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    Column("updated_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    CheckConstraint("state IN ('active', 'in_transit', 'trashed')", name="ck_assets_state"),
    # Zasób w koszu nie blokuje nowego zasobu w dawnym miejscu.
    Index(
        "uq_assets_library_group_key",
        "library_id",
        "group_key",
        unique=True,
        postgresql_where=text("state <> 'trashed'"),
    ),
)

asset_files = Table(
    "asset_files",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("asset_id", BigInteger, ForeignKey("assets.id"), nullable=False),
    Column("library_id", BigInteger, ForeignKey("libraries.id"), nullable=False),
    Column("rel_path", Text, nullable=False),  # zawsze BIEŻĄCE położenie, także w koszu
    Column("role", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("mtime", _TIMESTAMPTZ, nullable=False),
    Column("sha256", Text),  # całego pliku: kontrola przy przenoszeniu
    Column("content_hash", Text),  # bez tagów: porównywanie duplikatów
    Column("phash", Text),
    Column("dhash", Text),
    Column("width", Integer),
    Column("height", Integer),
    Column("is_animated", Boolean, nullable=False, server_default=false()),
    Column("brightness", Float),
    Column("contrast", Float),
    Column("sharpness", Float),
    Column("origin_hints", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("error", Text),
    Column("missing_since", _TIMESTAMPTZ),
    Column("created_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    Column("updated_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    Index(
        "uq_asset_files_library_rel_path",
        "library_id",
        "rel_path",
        unique=True,
        postgresql_where=text("missing_since IS NULL"),
    ),
    CheckConstraint(
        "role IN ('jpeg', 'heic', 'image', 'raw', 'live_video', 'sidecar')",
        name="ck_asset_files_role",
    ),
    CheckConstraint("size_bytes >= 0", name="ck_asset_files_size_bytes"),
    Index("idx_asset_files_asset_id", "asset_id"),
    Index("idx_asset_files_content_hash", "content_hash"),
)

file_operations = Table(
    "file_operations",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("batch_id", Uuid, nullable=False),
    # Bez ON DELETE CASCADE: dziennik jest podstawą cofania i nie może zniknąć z rekordem pliku.
    Column("asset_id", BigInteger, ForeignKey("assets.id"), nullable=False),
    Column("asset_file_id", BigInteger, ForeignKey("asset_files.id"), nullable=False),
    Column("src_path", Text, nullable=False),
    Column("dst_path", Text, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("state", Text, nullable=False),
    Column("error", Text),
    Column("created_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    Column("updated_at", _TIMESTAMPTZ, nullable=False, server_default=func.now()),
    CheckConstraint(
        "state IN ('moving', 'moved', 'restoring', 'restored', 'failed')",
        name="ck_file_operations_state",
    ),
    CheckConstraint("src_path <> dst_path", name="ck_file_operations_paths"),
    Index("idx_file_operations_batch_id", "batch_id"),
    Index("idx_file_operations_asset_id", "asset_id"),
    # Plik ma najwyżej jedną otwartą operację.
    Index(
        "uq_file_operations_open",
        "asset_file_id",
        unique=True,
        postgresql_where=text("state IN ('moving', 'moved', 'restoring')"),
    ),
)
