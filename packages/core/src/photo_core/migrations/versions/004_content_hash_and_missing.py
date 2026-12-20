"""`asset_files`: hasz treści bez tagów oraz znacznik pliku, który zniknął z dysku.

Wiersz z `missing_since` jest martwy: nie zajmuje już ścieżki (indeks częściowy), ale zostaje,
bo może do niego prowadzić dziennik `file_operations`.
"""

from alembic import op

revision: str = "004_content_hash_and_missing"
down_revision: str | None = "003_assets"
branch_labels: str | None = None
depends_on: str | None = None

_SCHEMA_SQL = """
ALTER TABLE asset_files ADD COLUMN content_hash TEXT;
ALTER TABLE asset_files ADD COLUMN missing_since TIMESTAMPTZ;
UPDATE asset_files SET content_hash = sha256;

ALTER TABLE asset_files DROP CONSTRAINT uq_asset_files_library_rel_path;
CREATE UNIQUE INDEX uq_asset_files_library_rel_path ON asset_files (library_id, rel_path)
    WHERE missing_since IS NULL;

DROP INDEX idx_asset_files_sha256;
CREATE INDEX idx_asset_files_content_hash ON asset_files (content_hash);
"""


def upgrade() -> None:
    op.execute(_SCHEMA_SQL)


def downgrade() -> None:
    raise NotImplementedError("Migracje są jednokierunkowe; cofanie schematu nie jest wspierane.")
