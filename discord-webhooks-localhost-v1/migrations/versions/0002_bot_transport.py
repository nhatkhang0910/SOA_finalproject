"""Keep legacy messages on webhooks while enabling bot-owned business cards."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = ("leave_request", "event_registration", "customer_order")


def upgrade():
    for table in TABLES:
        op.add_column(table, sa.Column("discord_transport", sa.String(), nullable=False,
                                      server_default="webhook"))
        op.create_check_constraint(f"ck_{table}_discord_transport", table,
                                   "discord_transport IN ('webhook','bot')")


def downgrade():
    for table in reversed(TABLES):
        op.drop_constraint(f"ck_{table}_discord_transport", table, type_="check")
        op.drop_column(table, "discord_transport")
