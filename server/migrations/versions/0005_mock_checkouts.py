"""Store simulated checkout outcomes separately from real provider orders."""

from alembic import op
import sqlalchemy as sa


revision = "0005_mock_checkouts"
down_revision = "0004_payment_features"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mock_checkouts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("merchant_id", sa.String(64), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("transaction_id", sa.String(64), sa.ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("amount_paise BETWEEN 100 AND 99999999", name="ck_mock_checkouts_amount"),
        sa.CheckConstraint("currency = 'inr'", name="ck_mock_checkouts_currency"),
        sa.CheckConstraint("status IN ('pending','completed','declined','cancelled')", name="ck_mock_checkouts_status"),
        sa.CheckConstraint("(status = 'completed' AND transaction_id IS NOT NULL) OR (status <> 'completed' AND transaction_id IS NULL)", name="ck_mock_checkouts_transaction"),
    )
    op.create_index("ix_mock_checkouts_merchant_created", "mock_checkouts", ["merchant_id", "created_at"])
    op.create_index("ix_mock_checkouts_expires_at", "mock_checkouts", ["expires_at"])


def downgrade():
    raise RuntimeError("Checkout history must be preserved. Restore a verified backup to roll back.")
