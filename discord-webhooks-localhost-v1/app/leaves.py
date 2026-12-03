from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from app.common import DB, IdemKey, Page, PageSize, business_event, one, page_of, record
from app.delivery import mutate
from app.models import LeaveRequest, now
from app.schemas import Approve, LeaveInput, LeaveStatus, Reject

router = APIRouter()
EMPLOYEE = "/employee/leave-requests"
BOSS = "/boss/leave-requests"


def event_for(row, db=None):
    fields = [("Mã nhân viên", row.employee_id), ("Nhân viên", row.employee_name),
              ("Từ ngày", row.from_date), ("Đến ngày", row.to_date), ("Lý do", row.reason),
              ("Trạng thái", row.status)]
    if row.employee_discord_user_id:
        fields.append(("Tài khoản nhân viên", row.employee_discord_user_id))
    if db is not None and row.status == "approved":
        from app.staffing import leave_staffing_context
        context = leave_staffing_context(db, row)
        fields.extend([("Ca trực bị ảnh hưởng", len(context["shifts"])),
                       ("Tổng người còn thiếu", context["shortage"])])
        if context["status"] == "UNKNOWN":
            fields.append(("Đối chiếu chưa đầy đủ", "Đơn cũ chưa liên kết tài khoản Discord."))
    if row.reviewed_by:
        fields.append(("Người duyệt", row.reviewed_by))
    if row.rejection_reason:
        fields.append(("Lý do từ chối", row.rejection_reason))
    title = {"pending": "Đơn xin nghỉ mới", "approved": "Đã duyệt đơn xin nghỉ",
             "rejected": "Đã từ chối đơn xin nghỉ"}[row.status]
    return business_event(row, "leave_request_id", "leave", title, f"Đơn xin nghỉ của {row.employee_name}",
                          row.reviewed_by or row.employee_name, fields)


@router.post(EMPLOYEE, status_code=201)
def submit(body: LeaveInput, request: Request, db: DB, key: IdemKey):
    employee = body.employeeDiscordUserId
    if employee is None:
        from app.auth import require_customer
        employee = require_customer(request)["id"]
    discord = request.app.state.discord
    if not discord.member_exists(employee):
        raise HTTPException(403, "Tài khoản nhân viên chưa tham gia server Discord.")
    def create():
        from app.auth import employee_code, employee_for
        profile = employee_for(db, employee)
        row = LeaveRequest(status="pending", employee_id=employee_code(profile),
                           employee_name=profile.full_name,
                           reason=body.reason, from_date=body.fromDate, to_date=body.toDate,
                           employee_discord_user_id=employee,
                           discord_channel_id=None, discord_transport="bot", channel_provisioning="PENDING")
        db.add(row)
        db.flush()
        return event_for(row, db)
    result = mutate(db, request, key, "leave:create", body.model_dump(mode="json", exclude_none=True), create)
    return contextual_result(db, result)


def render(db, row):
    from app.staffing import leave_staffing_context
    return {**record(row), "staffingContext": leave_staffing_context(db, row)}


def contextual_result(db, result):
    return {**result, "data": render(db, one(db, LeaveRequest, result["data"]["id"]))}


@router.get(EMPLOYEE)
@router.get(BOSS)
def list_leaves(db: DB, status: LeaveStatus | None = None, page: Page = 1, pageSize: PageSize = 20):
    query = select(LeaveRequest)
    if status:
        query = query.where(LeaveRequest.status == status)
    return page_of(db, query.order_by(LeaveRequest.created_at.desc(), LeaveRequest.id), page, pageSize,
                   lambda row: render(db, row))


@router.get(EMPLOYEE + "/by-employee/{employeeID}")
def by_employee(employeeID: str, db: DB, page: Page = 1, pageSize: PageSize = 20):
    query = select(LeaveRequest).where(LeaveRequest.employee_id == employeeID)
    return page_of(db, query.order_by(LeaveRequest.created_at.desc(), LeaveRequest.id), page, pageSize,
                   lambda row: render(db, row))


@router.get(EMPLOYEE + "/{id}")
def get_leave(id: UUID, db: DB):
    return {"data": render(db, one(db, LeaveRequest, id))}


def decide(db, request, id, body, key, status, reason=None, *, expected_version=None):
    from app.staffing import deliver_changes, leave_staffing_context, lock_staffing, refresh_coverage
    from app.models import WorkShift
    child_ids = []
    def update():
        lock_staffing(db)
        row = one(db, LeaveRequest, id, lock=True)
        if expected_version is not None and row.version != expected_version:
            raise HTTPException(409, "Bản ghi đã thay đổi. Vui lòng tải lại.")
        if row.status != "pending":
            raise HTTPException(409, "Đơn xin nghỉ đã được xử lý.")
        row.status, row.reviewed_by, row.rejection_reason = status, body.reviewerName, reason
        row.version += 1
        row.updated_at = now()
        if status == "approved":
            db.flush()
            context = leave_staffing_context(db, row)
            child_ids.extend(refresh_coverage(db, request, [one(db, WorkShift, shift["id"]) for shift in context["shifts"]]))
        return event_for(row, db)
    result = mutate(db, request, key, f"leave:{id}:{status}", body, update)
    notifications = deliver_changes(db, request, child_ids)
    return {**contextual_result(db, result), "relatedNotifications": notifications}


@router.post(BOSS + "/{id}/approve")
def approve(id: UUID, body: Approve, request: Request, db: DB, key: IdemKey):
    from app.staffing import actor_name
    body = body.model_copy(update={"reviewerName": actor_name(request)})
    return decide(db, request, id, body, key, "approved")


@router.post(BOSS + "/{id}/reject")
def reject(id: UUID, body: Reject, request: Request, db: DB, key: IdemKey):
    from app.staffing import actor_name
    body = body.model_copy(update={"reviewerName": actor_name(request)})
    return decide(db, request, id, body, key, "rejected", body.reasonForRejection)
