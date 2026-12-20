"""Model zasobów v3: `libraries`, `assets`, `asset_files`, `file_operations`.

Tabele z rewizji 001 i 002 zostają bez zmian. Danych nie przenosimy: skaner wypełni nowe
tabele od zera.
"""

from alembic import op

revision: str = "003_assets"
down_revision: str | None = "002_analysis_confidence_reason"
branch_labels: str | None = None
depends_on: str | None = None

_SCHEMA_SQL = """
CREATE TABLE libraries (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL CONSTRAINT uq_libraries_name UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE assets (
    id         BIGSERIAL PRIMARY KEY,
    library_id BIGINT NOT NULL REFERENCES libraries (id),
    group_key  TEXT NOT NULL,
    state      TEXT NOT NULL DEFAULT 'active'
               CONSTRAINT ck_assets_state CHECK (state IN ('active', 'in_transit', 'trashed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_assets_library_group_key ON assets (library_id, group_key)
    WHERE state <> 'trashed';

CREATE TABLE asset_files (
    id           BIGSERIAL PRIMARY KEY,
    asset_id     BIGINT NOT NULL REFERENCES assets (id),
    library_id   BIGINT NOT NULL REFERENCES libraries (id),
    rel_path     TEXT NOT NULL,
    role         TEXT NOT NULL CONSTRAINT ck_asset_files_role
                 CHECK (role IN ('jpeg', 'heic', 'image', 'raw', 'live_video', 'sidecar')),
    size_bytes   BIGINT NOT NULL CONSTRAINT ck_asset_files_size_bytes CHECK (size_bytes >= 0),
    mtime        TIMESTAMPTZ NOT NULL,
    sha256       TEXT,
    phash        TEXT,
    dhash        TEXT,
    width        INTEGER,
    height       INTEGER,
    is_animated  BOOLEAN NOT NULL DEFAULT FALSE,
    brightness   DOUBLE PRECISION,
    contrast     DOUBLE PRECISION,
    sharpness    DOUBLE PRECISION,
    origin_hints TEXT[] NOT NULL DEFAULT '{}',
    error        TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_asset_files_library_rel_path UNIQUE (library_id, rel_path)
);

CREATE INDEX idx_asset_files_asset_id ON asset_files (asset_id);
CREATE INDEX idx_asset_files_sha256 ON asset_files (sha256);

CREATE TABLE file_operations (
    id            BIGSERIAL PRIMARY KEY,
    batch_id      UUID NOT NULL,
    asset_id      BIGINT NOT NULL REFERENCES assets (id),
    asset_file_id BIGINT NOT NULL REFERENCES asset_files (id),
    src_path      TEXT NOT NULL,
    dst_path      TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    reason        TEXT NOT NULL,
    state         TEXT NOT NULL CONSTRAINT ck_file_operations_state
                  CHECK (state IN ('moving', 'moved', 'restoring', 'restored', 'failed')),
    error         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_file_operations_paths CHECK (src_path <> dst_path)
);

CREATE INDEX idx_file_operations_batch_id ON file_operations (batch_id);
CREATE INDEX idx_file_operations_asset_id ON file_operations (asset_id);
CREATE UNIQUE INDEX uq_file_operations_open ON file_operations (asset_file_id)
    WHERE state IN ('moving', 'moved', 'restoring');
"""


def upgrade() -> None:
    op.execute(_SCHEMA_SQL)


def downgrade() -> None:
    raise NotImplementedError("Migracje są jednokierunkowe; cofanie schematu nie jest wspierane.")
