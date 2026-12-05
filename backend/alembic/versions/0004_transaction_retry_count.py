"""Add durable retry tracking for pending transactions."""

from alembic import op
import sqlalchemy as sa

revision = "0004_transaction_retry_count"
down_revision = "0003_fraud_fields"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column(
        "d_transactions",
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
    )

def downgrade():
    raise RuntimeError("Downgrade disabled to protect data")
