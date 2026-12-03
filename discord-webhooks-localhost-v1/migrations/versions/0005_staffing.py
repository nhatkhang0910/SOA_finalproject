"""Employee leave, staffing gaps and replacement shift invitations."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def business_columns():
    return [sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("status", sa.String(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("discord_message_id", sa.String()), sa.Column("discord_channel_id", sa.String()),
            sa.Column("discord_transport", sa.String(), nullable=False, server_default="webhook"),
            sa.Column("lease_event_id", sa.Uuid()), sa.Column("uncertain_post", sa.Boolean(), nullable=False),
            sa.Column("lease_token", sa.Uuid()), sa.Column("lease_until", sa.DateTime(timezone=True))]


def upgrade():
    op.create_table("work_shift", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False), sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False), sa.Column("minimum_staff", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("minimum_staff BETWEEN 1 AND 50", name="ck_work_shift_minimum"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_work_shift_dates"))
    op.create_index("ix_work_shift_starts_at", "work_shift", ["starts_at"])
    op.create_table("shift_assignment", sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("shift_id", sa.Uuid(), sa.ForeignKey("work_shift.id"), nullable=False),
        sa.Column("discord_user_id", sa.String(), nullable=False), sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("shift_id", "discord_user_id", name="uq_shift_assignment_member"))
    op.create_index("ix_shift_assignment_shift_id", "shift_assignment", ["shift_id"])
    op.create_index("ix_shift_assignment_discord_user_id", "shift_assignment", ["discord_user_id"])
    op.create_table("coverage_alert", *business_columns(),
        sa.Column("shift_id", sa.Uuid(), sa.ForeignKey("work_shift.id"), nullable=False, unique=True),
        sa.Column("minimum_staff", sa.Integer(), nullable=False), sa.Column("available_staff", sa.Integer(), nullable=False),
        sa.Column("shortage", sa.Integer(), nullable=False),
        sa.CheckConstraint("status IN ('open','resolved')", name="ck_coverage_status"),
        sa.CheckConstraint("minimum_staff > 0 AND available_staff >= 0 AND shortage >= 0", name="ck_coverage_counts"),
        sa.CheckConstraint("discord_transport IN ('webhook','bot')", name="ck_coverage_transport"))
    op.create_table("shift_invitation", *business_columns(),
        sa.Column("shift_id", sa.Uuid(), sa.ForeignKey("work_shift.id"), nullable=False),
        sa.Column("invitee_discord_user_id", sa.String(), nullable=False), sa.Column("invitee_name", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False), sa.Column("responded_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending','accepted','declined','cancelled')", name="ck_invitation_status"),
        sa.CheckConstraint("discord_transport IN ('webhook','bot')", name="ck_invitation_transport"))
    op.create_index("ix_shift_invitation_shift_id", "shift_invitation", ["shift_id"])
    op.create_index("ix_shift_invitation_invitee_discord_user_id", "shift_invitation", ["invitee_discord_user_id"])
    op.create_index("uq_pending_shift_invitation", "shift_invitation", ["shift_id", "invitee_discord_user_id"],
                    unique=True, postgresql_where=sa.text("status = 'pending'"))
    for column, table in (("coverage_alert_id", "coverage_alert"), ("shift_invitation_id", "shift_invitation")):
        op.add_column("notification_event", sa.Column(column, sa.Uuid()))
        op.create_foreign_key("fk_notification_" + column, "notification_event", table, [column], ["id"])
        op.create_index("ix_notification_event_" + column, "notification_event", [column])
    constraints = sa.inspect(op.get_bind()).get_check_constraints("notification_event")
    for constraint in constraints:
        if "num_nonnulls" in constraint["sqltext"]:
            op.drop_constraint(constraint["name"], "notification_event", type_="check")
    op.create_check_constraint("ck_notification_target", "notification_event",
        "num_nonnulls(leave_request_id, registration_id, order_id, coverage_alert_id, shift_invitation_id) <= 1")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM work_shift)")):
        raise RuntimeError("Cannot downgrade staffing: preserve or export shifts and their notification history first.")
    op.drop_constraint("ck_notification_target", "notification_event", type_="check")
    for column in ("coverage_alert_id", "shift_invitation_id"):
        op.drop_index("ix_notification_event_" + column, table_name="notification_event")
        op.drop_constraint("fk_notification_" + column, "notification_event", type_="foreignkey")
        op.drop_column("notification_event", column)
    op.create_check_constraint("ck_notification_target", "notification_event", "num_nonnulls(leave_request_id, registration_id, order_id) <= 1")
    for table in ("shift_invitation", "coverage_alert", "shift_assignment", "work_shift"):
        op.drop_table(table)
