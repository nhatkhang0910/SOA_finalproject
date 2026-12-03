"""One leave-to-coverage workflow; notification delivery stays outside its transaction."""
from datetime import datetime, time, timedelta
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, text

from app import auth
from app.common import DB, IdemKey, Page, PageSize, business_channel, business_event, embed, one, page_of, record
from app.delivery import fingerprint, mutate, result, send_event
from app.models import CoverageAlert, Employee, LeaveRequest, NotificationEvent, ShiftAssignment, ShiftInvitation, WorkShift, now
from app.schemas import Body, InvitationInput, ShiftInput, ShiftMemberInput, StaffLeaveInput

router = APIRouter(prefix="/staffing")
staff_router = APIRouter(prefix="/staff-api")
Staff = Annotated[dict, Depends(auth.require_customer)]
StaffWrite = Annotated[dict, Depends(auth.require_customer_write)]
VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")


def lock_staffing(db):
    # A single domain lock serializes cross-shift availability checks for this classroom-sized roster.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('soa:staffing', 0))"))


def actor_name(request):
    identity = request.app.state.customer_identity(request)
    return f"{identity['displayName'][:64]} ({identity['employeeId']}; Discord:{identity['id']})" if identity else "Operator"


def verify_member(request, user_id):
    if not request.app.state.discord.member_exists(user_id):
        raise HTTPException(403, "Nhân viên cần tham gia server Discord trước khi được phân công.")


def days_for(shift):
    return (shift.starts_at.astimezone(VIETNAM).date(),
            (shift.ends_at-timedelta(microseconds=1)).astimezone(VIETNAM).date())


def absent_users(db, shift, users):
    if not users:
        return set()
    start, end = days_for(shift)
    return set(db.scalars(select(LeaveRequest.employee_discord_user_id).where(
        LeaveRequest.employee_discord_user_id.in_(users), LeaveRequest.status == "approved",
        LeaveRequest.from_date <= end, LeaveRequest.to_date >= start)))


def shift_for(db, shift):
    assignments = db.scalars(select(ShiftAssignment).where(ShiftAssignment.shift_id == shift.id)
                             .order_by(ShiftAssignment.created_at, ShiftAssignment.id)).all()
    absent = absent_users(db, shift, [person.discord_user_id for person in assignments])
    available = len([person for person in assignments if person.discord_user_id not in absent])
    return {**record(shift), "availableStaff": available, "shortage": max(shift.minimum_staff-available, 0),
            "assignments": [{**record(person), "available": person.discord_user_id not in absent} for person in assignments]}


def shift_context(db, shift_id):
    shift = one(db, WorkShift, shift_id)
    return {"shiftName": shift.name, "startsAt": shift.starts_at, "endsAt": shift.ends_at}


def alert_for(db, row):
    return {**record(row), **shift_context(db, row.shift_id)}


def invitation_for(db, row):
    return {**record(row), **shift_context(db, row.shift_id)}


def leave_staffing_context(db, leave):
    if not leave.employee_discord_user_id:
        return {"status": "UNKNOWN", "shifts": [], "shortage": 0}
    start = datetime.combine(leave.from_date, time.min, tzinfo=VIETNAM)
    finish = datetime.combine(leave.to_date, time.max, tzinfo=VIETNAM)
    shifts = db.scalars(select(WorkShift).join(ShiftAssignment).where(
        ShiftAssignment.discord_user_id == leave.employee_discord_user_id,
        WorkShift.starts_at <= finish, WorkShift.ends_at > start).order_by(WorkShift.starts_at, WorkShift.id)).all()
    summaries = [{key: value for key, value in shift_for(db, shift).items() if key != "assignments"} for shift in shifts]
    return {"status": "CHECKED", "shifts": summaries, "shortage": sum(shift["shortage"] for shift in summaries)}


def coverage_event(db, row):
    shift = one(db, WorkShift, row.shift_id)
    title = "Thiếu người trực" if row.status == "open" else "Ca trực đã đủ người"
    event = business_event(row, "coverage_alert_id", "coverage", title, shift.name, "Hệ thống điều phối", [
        ("Ca trực", shift.name), ("Bắt đầu", shift.starts_at.astimezone(VIETNAM).isoformat()),
        ("Kết thúc", shift.ends_at.astimezone(VIETNAM).isoformat()), ("Cần tối thiểu", row.minimum_staff),
        ("Có thể trực", row.available_staff), ("Còn thiếu", row.shortage), ("Trạng thái", row.status)])
    event.external_id = str(shift.id)
    if row.discord_transport == "bot" and row.status == "open":
        event.payload["components"] = [{"type": 1, "components": [{
            "type": 5, "custom_id": f"soa:coverage:invite:{row.id}:{row.version}",
            "placeholder": "Operator: chọn nhân viên để mời nhận ca", "min_values": 1, "max_values": 1,
        }]}]
    return event


def invitation_event(db, row, *, actor=None):
    shift = one(db, WorkShift, row.shift_id)
    title = {"pending": "Lời mời nhận ca thay", "accepted": "Đã xác nhận nhận ca",
             "declined": "Đã từ chối nhận ca", "cancelled": "Lời mời đã đóng — ca đã đủ người"}[row.status]
    event = business_event(row, "shift_invitation_id", "invitation", title, shift.name, actor or row.created_by, [
        ("Ca trực", shift.name), ("Bắt đầu", shift.starts_at.astimezone(VIETNAM).isoformat()),
        ("Kết thúc", shift.ends_at.astimezone(VIETNAM).isoformat()), ("Người được mời", row.invitee_name),
        ("Discord ID", row.invitee_discord_user_id), ("Trạng thái", row.status), ("Người điều phối", row.created_by)])
    event.external_id = str(shift.id)
    event.payload["content"] = f"<@{row.invitee_discord_user_id}>"
    event.payload["allowed_mentions"] = {"parse": [], "users": [row.invitee_discord_user_id]}
    return event


def queue_event(db, event, scope):
    event.scope, event.idempotency_key = scope, uuid5(NAMESPACE_URL, scope)
    event.payload_hash = fingerprint(event.payload)
    db.add(event)
    db.flush()
    return event.id


def refresh_coverage(db, request, shifts):
    """Called under the domain lock; saves derived events in the caller's transaction."""
    events = []
    db.flush()
    for shift in shifts:
        current = shift_for(db, shift)
        if current["shortage"] == 0:
            pending = db.scalars(select(ShiftInvitation).where(ShiftInvitation.shift_id == shift.id,
                                ShiftInvitation.status == "pending").with_for_update()).all()
            for invitation in pending:
                invitation.status = "cancelled"
                invitation.version += 1
                invitation.updated_at = now()
                db.flush()
                events.append(queue_event(db, invitation_event(db, invitation, actor="Hệ thống điều phối"),
                                          f"invitation:{invitation.id}:v{invitation.version}"))
        alert = db.scalar(select(CoverageAlert).where(CoverageAlert.shift_id == shift.id).with_for_update())
        if alert is None and current["shortage"] == 0:
            continue
        values = (shift.minimum_staff, current["availableStaff"], current["shortage"])
        if alert is not None and (alert.minimum_staff, alert.available_staff, alert.shortage) == values:
            continue
        if alert is None:
            discord = request.app.state.discord
            alert = CoverageAlert(shift_id=shift.id, discord_channel_id=business_channel(discord, "coverage"),
                                  discord_transport=getattr(discord, "business_transport", "webhook"))
            db.add(alert)
        else:
            alert.version += 1
            alert.updated_at = now()
        alert.minimum_staff, alert.available_staff, alert.shortage = values
        alert.status = "open" if alert.shortage else "resolved"
        db.flush()
        events.append(queue_event(db, coverage_event(db, alert), f"coverage:{alert.id}:v{alert.version}"))
    return events


def deliver_changes(db, request, event_ids):
    notifications = []
    for event_id in event_ids:
        db.rollback()  # End mutate()'s response read before the next delivery transaction.
        send_event(db, request.app.state.discord, event_id)
        notifications.append(result(db, event_id)["notification"])
    return notifications


def availability_check(db, shift, user_id, *, allow_same=False):
    if absent_users(db, shift, [user_id]):
        raise HTTPException(409, "Nhân viên đã được duyệt nghỉ trong thời gian ca trực.")
    if not allow_same and db.scalar(select(ShiftAssignment.id).where(
            ShiftAssignment.shift_id == shift.id, ShiftAssignment.discord_user_id == user_id)):
        raise HTTPException(409, "Nhân viên đã có trong ca trực này.")
    overlap = db.scalar(select(ShiftAssignment.id).join(WorkShift).where(
        ShiftAssignment.discord_user_id == user_id, WorkShift.id != shift.id,
        WorkShift.starts_at < shift.ends_at, WorkShift.ends_at > shift.starts_at))
    if overlap:
        raise HTTPException(409, "Nhân viên đã được phân công một ca khác trùng thời gian.")


def activity(shift, title, actor):
    return NotificationEvent(type="activity", source="staffing", title=title, description=shift.name,
        actor=actor, external_id=str(shift.id), payload=embed(title, shift.name, [], "staffing"))


@router.get("/shifts")
def list_shifts(db: DB, page: Page = 1, pageSize: PageSize = 20):
    return page_of(db, select(WorkShift).order_by(WorkShift.starts_at, WorkShift.id), page, pageSize,
                   lambda row: shift_for(db, row))


@router.get("/employees")
def employees(db: DB):
    people = db.scalars(select(Employee).where(Employee.full_name.is_not(None))
                        .order_by(Employee.full_name, Employee.id)).all()
    return {"data": [{"employeeId": auth.employee_code(person), "discordUserId": person.discord_user_id,
                      "fullName": person.full_name} for person in people]}


@router.post("/shifts", status_code=201)
def create_shift(body: ShiftInput, request: Request, db: DB, key: IdemKey):
    for member in body.assignments:
        verify_member(request, member.discordUserId)
    actor, child_ids = actor_name(request), []
    def create():
        lock_staffing(db)
        shift = WorkShift(name=body.name, starts_at=body.startsAt, ends_at=body.endsAt, minimum_staff=body.minimumStaff)
        db.add(shift)
        db.flush()
        for member in body.assignments:
            employee = auth.employee_for(db, member.discordUserId)
            # Initial published rosters may contain approved leave; coverage must expose that gap.
            overlap = db.scalar(select(ShiftAssignment.id).join(WorkShift).where(
                ShiftAssignment.discord_user_id == member.discordUserId, WorkShift.id != shift.id,
                WorkShift.starts_at < shift.ends_at, WorkShift.ends_at > shift.starts_at))
            if overlap:
                raise HTTPException(409, "Nhân viên đã có ca trực khác trùng thời gian.")
            db.add(ShiftAssignment(shift_id=shift.id, discord_user_id=member.discordUserId, display_name=employee.full_name))
        child_ids.extend(refresh_coverage(db, request, [shift]))
        return activity(shift, "Công bố ca trực", actor)
    response = mutate(db, request, key, "staffing:shift:create", body, create)
    shift_id = UUID(one(db, NotificationEvent, response["notification"]["eventId"]).external_id)
    children = deliver_changes(db, request, child_ids)
    return {**response, "data": shift_for(db, one(db, WorkShift, shift_id)), "relatedNotifications": children}


@router.post("/shifts/{id}/assignments", status_code=201)
def assign_member(id: UUID, body: ShiftMemberInput, request: Request, db: DB, key: IdemKey):
    verify_member(request, body.discordUserId)
    actor, child_ids = actor_name(request), []
    def assign():
        lock_staffing(db)
        employee = auth.employee_for(db, body.discordUserId)
        shift = one(db, WorkShift, id)
        availability_check(db, shift, body.discordUserId)
        if len(shift_for(db, shift)["assignments"]) >= 50:
            raise HTTPException(409, "Ca trực đã đạt giới hạn 50 người của demo.")
        db.add(ShiftAssignment(shift_id=id, discord_user_id=body.discordUserId, display_name=employee.full_name))
        child_ids.extend(refresh_coverage(db, request, [shift]))
        return activity(shift, "Bổ sung phân công ca trực", actor)
    response = mutate(db, request, key, f"staffing:shift:{id}:assign", body, assign)
    children = deliver_changes(db, request, child_ids)
    return {**response, "data": shift_for(db, one(db, WorkShift, id)), "relatedNotifications": children}


@router.get("/alerts")
def list_alerts(db: DB, status: Literal["open", "resolved"] | None = None, page: Page = 1, pageSize: PageSize = 20):
    query = select(CoverageAlert)
    if status is not None:
        query = query.where(CoverageAlert.status == status)
    return page_of(db, query.order_by(CoverageAlert.updated_at.desc(), CoverageAlert.id),
                   page, pageSize, lambda row: alert_for(db, row))


@router.get("/shifts/{id}/invitations")
def list_shift_invitations(id: UUID, db: DB, page: Page = 1, pageSize: PageSize = 20):
    one(db, WorkShift, id)
    return page_of(db, select(ShiftInvitation).where(ShiftInvitation.shift_id == id)
                   .order_by(ShiftInvitation.created_at.desc(), ShiftInvitation.id),
                   page, pageSize, lambda row: invitation_for(db, row))


@router.post("/shifts/{id}/invitations", status_code=201)
def create_invitation(id: UUID, body: InvitationInput, request: Request, db: DB, key: IdemKey):
    return invite_employee(db, request, id, body, key, actor=actor_name(request))


def invite_employee(db, request, id, body, key, *, actor, alert_id=None, expected_version=None):
    verify_member(request, body.inviteeDiscordUserId)
    def create():
        lock_staffing(db)
        if alert_id is not None:
            alert = one(db, CoverageAlert, alert_id, lock=True)
            if alert.shift_id != id or alert.status != "open" or alert.version != expected_version:
                raise HTTPException(409, "Cảnh báo thiếu người đã thay đổi. Hãy dùng thẻ mới nhất.")
        employee = db.scalar(select(Employee).where(Employee.discord_user_id == body.inviteeDiscordUserId))
        if employee is None or not employee.full_name:
            raise HTTPException(409, "Nhân viên được mời cần đăng nhập web và hoàn tất hồ sơ họ tên trước.")
        shift = one(db, WorkShift, id)
        if shift.ends_at <= now():
            raise HTTPException(409, "Ca trực đã kết thúc; không thể gửi lời mời nhận ca thay.")
        if shift_for(db, shift)["shortage"] == 0:
            raise HTTPException(409, "Ca đã đủ người, không cần mời nhận ca thay.")
        availability_check(db, shift, body.inviteeDiscordUserId)
        if db.scalar(select(ShiftInvitation.id).where(ShiftInvitation.shift_id == id,
                ShiftInvitation.invitee_discord_user_id == body.inviteeDiscordUserId, ShiftInvitation.status == "pending")):
            raise HTTPException(409, "Nhân viên đã có lời mời đang chờ cho ca này.")
        row = ShiftInvitation(shift_id=id, invitee_discord_user_id=body.inviteeDiscordUserId,
            invitee_name=employee.full_name, created_by=actor, status="pending",
            discord_channel_id=None, discord_transport="bot", channel_provisioning="PENDING")
        db.add(row)
        db.flush()
        return invitation_event(db, row)
    response = mutate(db, request, key, f"staffing:shift:{id}:invite", body, create)
    return {**response, "data": invitation_for(db, one(db, ShiftInvitation, response["data"]["id"]))}


def owned_invitation(db, id, user_id):
    row = one(db, ShiftInvitation, id)
    if row.invitee_discord_user_id != user_id:
        raise HTTPException(404, "Không tìm thấy lời mời của bạn.")
    return row


def respond_invitation(db, request, id, body, key, status, *, actor_user_id, expected_version=None):
    if status not in ("accepted", "declined"):
        raise HTTPException(422, "Phản hồi lời mời không hợp lệ.")
    verify_member(request, actor_user_id)
    child_ids = []
    def respond():
        lock_staffing(db)
        employee = auth.employee_for(db, actor_user_id)
        row = one(db, ShiftInvitation, id, lock=True)
        if row.status != "pending" or (expected_version is not None and row.version != expected_version):
            raise HTTPException(409, "Lời mời đã được xử lý hoặc thay đổi. Hãy tải lại.")
        shift = one(db, WorkShift, row.shift_id)
        if status == "accepted":
            if shift.ends_at <= now():
                raise HTTPException(409, "Ca trực đã kết thúc; không thể nhận ca thay.")
            current = shift_for(db, shift)
            if current["shortage"] == 0:
                raise HTTPException(409, "Ca đã đủ người; không thể nhận thêm ca thay.")
            if len(current["assignments"]) >= 50:
                raise HTTPException(409, "Ca trực đã đạt giới hạn 50 người của demo.")
            availability_check(db, shift, actor_user_id)
            db.add(ShiftAssignment(shift_id=shift.id, discord_user_id=actor_user_id, display_name=employee.full_name))
        row.status, row.responded_at = status, now()
        row.version += 1
        row.updated_at = now()
        child_ids.extend(refresh_coverage(db, request, [shift]))
        return invitation_event(db, row, actor=f"{employee.full_name[:64]} ({auth.employee_code(employee)}; Discord:{actor_user_id})")
    response = mutate(db, request, key, f"staffing:invitation:{id}:{status}", body, respond,
                      authorize=lambda: owned_invitation(db, id, actor_user_id))
    children = deliver_changes(db, request, child_ids)
    return {**response, "data": invitation_for(db, one(db, ShiftInvitation, id)), "relatedNotifications": children}


@staff_router.get("/invitations")
def own_invitations(db: DB, identity: Staff, page: Page = 1, pageSize: PageSize = 20):
    return page_of(db, select(ShiftInvitation).where(ShiftInvitation.invitee_discord_user_id == identity["id"])
                   .order_by(ShiftInvitation.created_at.desc(), ShiftInvitation.id),
                   page, pageSize, lambda row: invitation_for(db, row))


@staff_router.post("/invitations/{id}/accept")
def accept_invitation(id: UUID, body: Body, request: Request, db: DB, key: IdemKey, identity: StaffWrite):
    return respond_invitation(db, request, id, body, key, "accepted", actor_user_id=identity["id"])


@staff_router.post("/invitations/{id}/decline")
def decline_invitation(id: UUID, body: Body, request: Request, db: DB, key: IdemKey, identity: StaffWrite):
    return respond_invitation(db, request, id, body, key, "declined", actor_user_id=identity["id"])


@staff_router.get("/leave-requests")
def own_leaves(db: DB, identity: Staff, page: Page = 1, pageSize: PageSize = 20):
    from app.leaves import render
    return page_of(db, select(LeaveRequest).where(LeaveRequest.employee_discord_user_id == identity["id"])
                   .order_by(LeaveRequest.created_at.desc(), LeaveRequest.id), page, pageSize,
                   lambda row: render(db, row))


@staff_router.post("/leave-requests", status_code=201)
def submit_own_leave(body: StaffLeaveInput, request: Request, db: DB, key: IdemKey, identity: StaffWrite):
    from app.leaves import contextual_result, event_for
    verify_member(request, identity["id"])
    def create():
        row = LeaveRequest(status="pending", employee_id=identity["employeeId"], employee_name=identity["fullName"],
            employee_discord_user_id=identity["id"], reason=body.reason, from_date=body.fromDate, to_date=body.toDate,
            discord_channel_id=None, discord_transport="bot", channel_provisioning="PENDING")
        db.add(row)
        db.flush()
        return event_for(row, db)
    return contextual_result(db, mutate(db, request, key, f"leave:self:{identity['id']}:create", body, create))
