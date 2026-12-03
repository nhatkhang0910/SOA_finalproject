"""Stable employee identity and explicitly completed employee profiles."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("employee",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("discord_user_id", sa.String(), nullable=False, unique=True),
        sa.Column("full_name", sa.String()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM employee)")):
        raise RuntimeError("Cannot downgrade employee profiles: preserve or export stable employee identities first.")
    op.drop_table("employee")
