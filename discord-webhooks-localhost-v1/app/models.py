from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Identity, Index, UniqueConstraint, case, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB}


class Lease:
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None]


class BusinessRecord(Lease):
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    status: Mapped[str]
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now)
    discord_message_id: Mapped[str | None]
    discord_channel_id: Mapped[str | None]
    discord_transport: Mapped[str] = mapped_column(default="webhook", server_default="webhook")
    lease_event_id: Mapped[UUID | None]
    uncertain_post: Mapped[bool] = mapped_column(default=False)


class LeaveRequest(BusinessRecord, Base):
    __tablename__ = "leave_request"
    __table_args__ = (
        CheckConstraint("status IN ('pending','approved','rejected')"),
        CheckConstraint("discord_transport IN ('webhook','bot')", name="ck_leave_request_discord_transport"),
        CheckConstraint("channel_provisioning IN ('NONE','PENDING','CREATING','READY','FAILED','UNKNOWN')",
                        name="ck_leave_channel_provisioning"),
        CheckConstraint("to_date >= from_date"),
    )
    employee_id: Mapped[str] = mapped_column(index=True)
    channel_provisioning: Mapped[str] = mapped_column(default="NONE", server_default="NONE")
    employee_name: Mapped[str]
    employee_discord_user_id: Mapped[str | None] = mapped_column(index=True)
    reason: Mapped[str]
    from_date: Mapped[date]
    to_date: Mapped[date]
    reviewed_by: Mapped[str | None]
    rejection_reason: Mapped[str | None]


class Employee(Base):
    __tablename__ = "employee"
    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    discord_user_id: Mapped[str] = mapped_column(unique=True)
    full_name: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(default=now, server_default=func.now())


class CustomerSession(Base):
    __tablename__ = "customer_session"
    key_hash: Mapped[str] = mapped_column(primary_key=True)
    expires_at: Mapped[datetime]
    user_id: Mapped[str | None]
    display_name: Mapped[str | None]
    csrf_token: Mapped[str | None]
    oauth_state: Mapped[str | None]
    pkce_verifier: Mapped[str | None]


class WorkShift(Base):
    __tablename__ = "work_shift"
    __table_args__ = (CheckConstraint("minimum_staff BETWEEN 1 AND 50", name="ck_work_shift_minimum"),
                      CheckConstraint("ends_at > starts_at", name="ck_work_shift_dates"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str]
    starts_at: Mapped[datetime] = mapped_column(index=True)
    ends_at: Mapped[datetime]
    minimum_staff: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=now)


class ShiftAssignment(Base):
    __tablename__ = "shift_assignment"
    __table_args__ = (UniqueConstraint("shift_id", "discord_user_id", name="uq_shift_assignment_member"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    shift_id: Mapped[UUID] = mapped_column(ForeignKey("work_shift.id"), index=True)
    discord_user_id: Mapped[str] = mapped_column(index=True)
    display_name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=now)


class CoverageAlert(BusinessRecord, Base):
    __tablename__ = "coverage_alert"
    __table_args__ = (CheckConstraint("status IN ('open','resolved')", name="ck_coverage_status"),
                      CheckConstraint("minimum_staff > 0 AND available_staff >= 0 AND shortage >= 0", name="ck_coverage_counts"),
                      CheckConstraint("discord_transport IN ('webhook','bot')", name="ck_coverage_transport"))
    shift_id: Mapped[UUID] = mapped_column(ForeignKey("work_shift.id"), unique=True)
    minimum_staff: Mapped[int]
    available_staff: Mapped[int]
    shortage: Mapped[int]


class ShiftInvitation(BusinessRecord, Base):
    __tablename__ = "shift_invitation"
    __table_args__ = (
        CheckConstraint("status IN ('pending','accepted','declined','cancelled')", name="ck_invitation_status"),
        CheckConstraint("discord_transport IN ('webhook','bot')", name="ck_invitation_transport"),
        CheckConstraint("channel_provisioning IN ('NONE','PENDING','CREATING','READY','FAILED','UNKNOWN')",
                        name="ck_invitation_channel_provisioning"),
        Index("uq_pending_shift_invitation", "shift_id", "invitee_discord_user_id", unique=True,
              postgresql_where=text("status = 'pending'")),
    )
    shift_id: Mapped[UUID] = mapped_column(ForeignKey("work_shift.id"), index=True)
    invitee_discord_user_id: Mapped[str] = mapped_column(index=True)
    invitee_name: Mapped[str]
    channel_provisioning: Mapped[str] = mapped_column(default="NONE", server_default="NONE")
    created_by: Mapped[str]
    responded_at: Mapped[datetime | None]


class NotificationEvent(Lease, Base):
    __tablename__ = "notification_event"
    __table_args__ = (
        UniqueConstraint("scope", "idempotency_key", name="uq_notification_idempotency"),
        CheckConstraint("num_nonnulls(leave_request_id, coverage_alert_id, shift_invitation_id) <= 1", name="ck_notification_target"),
        CheckConstraint("status IN ('PENDING','SENDING','SENT','FAILED','UNKNOWN','SUPERSEDED')"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    type: Mapped[str]
    source: Mapped[str]
    title: Mapped[str]
    description: Mapped[str]
    payload: Mapped[dict]
    occurred_at: Mapped[datetime] = mapped_column(default=now, index=True)
    actor: Mapped[str | None]
    leave_request_id: Mapped[UUID | None] = mapped_column(ForeignKey("leave_request.id"), index=True)
    coverage_alert_id: Mapped[UUID | None] = mapped_column(ForeignKey("coverage_alert.id"), index=True)
    shift_invitation_id: Mapped[UUID | None] = mapped_column(ForeignKey("shift_invitation.id"), index=True)
    business_version: Mapped[int | None]
    status: Mapped[str] = mapped_column(default="PENDING")
    discord_message_id: Mapped[str | None]
    attempt_count: Mapped[int] = mapped_column(default=0)
    last_attempt_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None]
    retry_after_at: Mapped[datetime | None]
    external_id: Mapped[str | None]
    scope: Mapped[str]
    idempotency_key: Mapped[UUID]
    payload_hash: Mapped[str]
    retry_keys: Mapped[dict] = mapped_column(default=dict)

    @hybrid_property
    def delivery_status(self):
        if self.status == "SENDING" and self.lease_until <= now():
            return "UNKNOWN"
        return self.status

    @delivery_status.inplace.expression
    @classmethod
    def _delivery_status_sql(cls):
        return case(((cls.status == "SENDING") & (cls.lease_until <= func.now()), "UNKNOWN"),
                    else_=cls.status)
