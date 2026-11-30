"""Schemat początkowy: `photos`, `photo_embeddings`, `photo_analysis` (dawniej 001_init.sql).

SQL jest przeniesiony bez zmian, więc wynik na bazie jest identyczny jak przy pliku .sql.
Po zastosowaniu nie edytuj tej rewizji: zmiany schematu idą do nowych rewizji.
"""

from alembic import op

revision: str = "001_init"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

_SCHEMA_SQL = """
CREATE TABLE photos (
    id           BIGSERIAL PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE,
    sha256       TEXT,
    phash        TEXT,
    dhash        TEXT,
    size_bytes   BIGINT NOT NULL CHECK (size_bytes >= 0),
    mtime        TIMESTAMPTZ NOT NULL,
    width        INTEGER CHECK (width >= 0),
    height       INTEGER CHECK (height >= 0),
    is_animated  BOOLEAN NOT NULL DEFAULT FALSE,
    brightness   DOUBLE PRECISION,
    contrast     DOUBLE PRECISION,
    sharpness    DOUBLE PRECISION,
    origin_hints TEXT[] NOT NULL DEFAULT '{}',
    status       TEXT NOT NULL DEFAULT 'scanned'
                 CHECK (status IN ('scanned', 'embedded', 'analyzed', 'error')),
    error        TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_photos_sha256 ON photos (sha256);
CREATE INDEX idx_photos_phash ON photos (phash);
CREATE INDEX idx_photos_status ON photos (status);

CREATE TABLE photo_embeddings (
    photo_id   BIGINT NOT NULL REFERENCES photos (id) ON DELETE CASCADE,
    model_name TEXT NOT NULL,
    dim        INTEGER NOT NULL CHECK (dim > 0),
    vector     DOUBLE PRECISION[] NOT NULL CHECK (cardinality(vector) = dim),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (photo_id, model_name)
);

CREATE TABLE photo_analysis (
    id          BIGSERIAL PRIMARY KEY,
    photo_id    BIGINT NOT NULL REFERENCES photos (id) ON DELETE CASCADE,
    sha256      TEXT NOT NULL,
    model       TEXT NOT NULL,
    category    TEXT NOT NULL,
    confidence  DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    keep_hint   TEXT NOT NULL CHECK (keep_hint IN ('keep', 'review', 'discard')),
    summary     TEXT NOT NULL DEFAULT '',
    tags        TEXT[] NOT NULL DEFAULT '{}',
    ocr_excerpt TEXT,
    analyzed_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_photo_analysis_sha256_model UNIQUE (sha256, model)
);

CREATE INDEX idx_photo_analysis_photo_id ON photo_analysis (photo_id);
"""


def upgrade() -> None:
    op.execute(_SCHEMA_SQL)


def downgrade() -> None:
    raise NotImplementedError("Migracje są jednokierunkowe; cofanie schematu nie jest wspierane.")
