"""Persist private leave and shift invitation channel provisioning."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    for table, prefix in (("leave_request", "leave"), ("shift_invitation", "invitation")):
        op.add_column(table, sa.Column("channel_provisioning", sa.String(), nullable=False, server_default="NONE"))
        op.create_check_constraint(f"ck_{prefix}_channel_provisioning", table,
            "channel_provisioning IN ('NONE','PENDING','CREATING','READY','FAILED','UNKNOWN')")


def downgrade():
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM leave_request WHERE channel_provisioning <> 'NONE')
            OR EXISTS (SELECT 1 FROM shift_invitation WHERE channel_provisioning <> 'NONE')
    """)):
        raise RuntimeError("Cannot downgrade private cases: preserve private channel routing and provisioning first.")
    for table, prefix in (("leave_request", "leave"), ("shift_invitation", "invitation")):
        op.drop_constraint(f"ck_{prefix}_channel_provisioning", table, type_="check")
        op.drop_column(table, "channel_provisioning")
