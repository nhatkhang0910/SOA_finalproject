"""Remove the retired event, ticket and order domain from the runtime schema."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    connection.execute(sa.text("DELETE FROM notification_event WHERE registration_id IS NOT NULL OR order_id IS NOT NULL OR type IN ('registration','order') OR source = 'workshop-schedule'"))
    op.drop_constraint("ck_notification_target", "notification_event", type_="check")
    for foreign in sa.inspect(connection).get_foreign_keys("notification_event"):
        if set(foreign["constrained_columns"]) & {"registration_id", "order_id"}:
            op.drop_constraint(foreign["name"], "notification_event", type_="foreignkey")
    op.drop_column("notification_event", "registration_id")
    op.drop_column("notification_event", "order_id")
    op.drop_table("customer_order")
    op.drop_table("event_registration")
    op.drop_table("seminar_event")
    op.create_check_constraint("ck_notification_target", "notification_event",
        "num_nonnulls(leave_request_id, coverage_alert_id, shift_invitation_id) <= 1")


def downgrade():
    raise RuntimeError("Cannot restore retired business data after removal. Use an explicitly prepared database restore instead.")
