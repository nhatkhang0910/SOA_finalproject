"""Link employee leave and workshop orders without guessing legacy ownership."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("leave_request", sa.Column("employee_discord_user_id", sa.String(), nullable=True))
    op.create_index("ix_leave_request_employee_discord_user_id", "leave_request", ["employee_discord_user_id"])
    op.add_column("customer_order", sa.Column("registration_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("fk_customer_order_registration_id", "customer_order", "event_registration", ["registration_id"], ["id"])
    op.create_index("ix_customer_order_registration_id", "customer_order", ["registration_id"])


def downgrade():
    linked = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM leave_request WHERE employee_discord_user_id IS NOT NULL)
            OR EXISTS (SELECT 1 FROM customer_order WHERE registration_id IS NOT NULL)
    """))
    if linked:
        raise RuntimeError("Cannot downgrade workshop links: preserve or export linked employee leave and booking orders first.")
    op.drop_index("ix_customer_order_registration_id", table_name="customer_order")
    op.drop_constraint("fk_customer_order_registration_id", "customer_order", type_="foreignkey")
    op.drop_column("customer_order", "registration_id")
    op.drop_index("ix_leave_request_employee_discord_user_id", table_name="leave_request")
    op.drop_column("leave_request", "employee_discord_user_id")
