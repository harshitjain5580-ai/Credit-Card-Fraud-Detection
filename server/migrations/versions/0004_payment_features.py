"""Keep verified payment model inputs separate from historical PCA features."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0004_payment_features"
down_revision = "0003_account_security"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("transactions", sa.Column("payment_features", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=True))


def downgrade():
    raise RuntimeError("Verified payment inputs must be preserved. Restore a verified backup to roll back.")
