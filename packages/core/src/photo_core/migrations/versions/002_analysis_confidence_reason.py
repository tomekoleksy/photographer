"""Uzasadnienie pewności wyniku VLM (dawniej 002_analysis_confidence_reason.sql).

Kolumna nullable: istniejące wiersze `photo_analysis` dostają NULL, nic nie jest kasowane.
CHECK pilnuje limitu 300 znaków (char_length), tak jak model pydantic `PhotoAnalysis`.
"""

import sqlalchemy as sa
from alembic import op

revision: str = "002_analysis_confidence_reason"
down_revision: str | None = "001_init"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("photo_analysis", sa.Column("confidence_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_photo_analysis_confidence_reason_len",
        "photo_analysis",
        "confidence_reason IS NULL OR char_length(confidence_reason) <= 300",
    )


def downgrade() -> None:
    raise NotImplementedError("Migracje są jednokierunkowe; cofanie schematu nie jest wspierane.")
