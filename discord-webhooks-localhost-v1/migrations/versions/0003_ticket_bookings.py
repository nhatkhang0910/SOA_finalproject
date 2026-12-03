"""Ticket quantities, trusted owners, durable destinations and customer sessions."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = ("leave_request", "event_registration", "customer_order")


def upgrade():
    for table in TABLES:
        op.add_column(table, sa.Column("discord_channel_id", sa.String(), nullable=True))
    op.add_column("event_registration", sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("event_registration", sa.Column("cancelled_quantity", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("event_registration", sa.Column("owner_discord_user_id", sa.String(), nullable=True))
    op.add_column("event_registration", sa.Column("channel_provisioning", sa.String(), nullable=False, server_default="NONE"))
    op.execute("UPDATE event_registration SET cancelled_quantity = quantity WHERE status = 'cancelled'")
    op.create_check_constraint("ck_registration_quantity", "event_registration", "quantity BETWEEN 1 AND 10")
    op.create_check_constraint("ck_registration_cancelled_quantity", "event_registration", "cancelled_quantity BETWEEN 0 AND quantity")
    op.create_check_constraint("ck_registration_channel_provisioning", "event_registration",
                               "channel_provisioning IN ('NONE','PENDING','CREATING','READY','FAILED','UNKNOWN')")
    op.drop_index("uq_active_attendee", table_name="event_registration")
    op.create_table("customer_session",
        sa.Column("key_hash", sa.String(), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String()), sa.Column("display_name", sa.String()),
        sa.Column("csrf_token", sa.String()), sa.Column("oauth_state", sa.String()),
        sa.Column("pkce_verifier", sa.String()))


def downgrade():
    incompatible = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM event_registration WHERE quantity <> 1)
            OR EXISTS (SELECT 1 FROM event_registration WHERE status = 'registered'
                       GROUP BY event_id, attendee_code HAVING COUNT(*) > 1)
            OR EXISTS (SELECT 1 FROM event_registration WHERE owner_discord_user_id IS NOT NULL
                       OR channel_provisioning <> 'NONE' OR discord_channel_id IS NOT NULL)
            OR EXISTS (SELECT 1 FROM leave_request WHERE discord_channel_id IS NOT NULL)
            OR EXISTS (SELECT 1 FROM customer_order WHERE discord_channel_id IS NOT NULL)
    """))
    if incompatible:
        raise RuntimeError("Cannot downgrade ticket bookings: retain or export ticket quantities, owners and channel routing before restoring migration 0002.")
    op.create_index("uq_active_attendee", "event_registration", ["event_id", "attendee_code"], unique=True,
                    postgresql_where=sa.text("status = 'registered'"))
    op.drop_table("customer_session")
    for name in ("ck_registration_channel_provisioning", "ck_registration_cancelled_quantity", "ck_registration_quantity"):
        op.drop_constraint(name, "event_registration", type_="check")
    for column in ("channel_provisioning", "owner_discord_user_id", "cancelled_quantity", "quantity"):
        op.drop_column("event_registration", column)
    for table in reversed(TABLES):
        op.drop_column(table, "discord_channel_id")
