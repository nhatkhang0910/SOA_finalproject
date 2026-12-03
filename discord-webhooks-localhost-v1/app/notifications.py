from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import func, or_, select

from app.common import DB, IdemKey, Page, PageSize, embed, one, page_of, record
from app.delivery import mutate, result, send_event
from app.models import CoverageAlert, LeaveRequest, NotificationEvent, ShiftInvitation, WorkShift
from app.schemas import DeliveryStatus, EventType, LabInput, Retry

router = APIRouter()
HISTORY = "/notification-events"


@router.post(HISTORY, status_code=201)
def publish(body: LabInput, request: Request, db: DB, key: IdemKey):
    def create():
        payload = embed(body.title, body.description, [f.model_dump() for f in body.fields], body.source)
        return NotificationEvent(type=body.type, title=body.title, source=body.source,
                                 description=body.description, actor=body.source,
                                 external_id=body.externalId, payload=payload)
    return mutate(db, request, key, "notification:create", body, create)


@router.get(HISTORY)
def history(db: DB, type: EventType | None = None, status: DeliveryStatus | None = None,
            leaveRequestId: UUID | None = None, coverageAlertId: UUID | None = None,
            shiftInvitationId: UUID | None = None, q: str | None = None, page: Page = 1, pageSize: PageSize = 20):
    query = select(NotificationEvent)
    for col, value in ((NotificationEvent.type, type), (NotificationEvent.delivery_status, status),
                       (NotificationEvent.leave_request_id, leaveRequestId),
                       (NotificationEvent.coverage_alert_id, coverageAlertId),
                       (NotificationEvent.shift_invitation_id, shiftInvitationId)):
        if value is not None:
            query = query.where(col == value)
    if q and q.strip():
        query = query.where(or_(*(col.icontains(q.strip(), autoescape=True) for col in (
            NotificationEvent.title, NotificationEvent.description, NotificationEvent.source,
            NotificationEvent.actor, NotificationEvent.external_id))))
    return page_of(db, query.order_by(NotificationEvent.occurred_at.desc(), NotificationEvent.id), page, pageSize)


@router.get(HISTORY + "/{id}")
def detail(id: UUID, db: DB):
    return {"data": record(one(db, NotificationEvent, id))}


@router.post(HISTORY + "/{id}/retry")
def retry_send(id: UUID, body: Retry, request: Request, db: DB, key: IdemKey):
    send_event(db, request.app.state.discord, id, key=key, retry=body)
    return result(db, id, event_data=True)


@router.get("/overview")
def overview(db: DB):
    def count(model, *clauses):
        return select(func.count()).select_from(model).where(*clauses).scalar_subquery()
    status = NotificationEvent.delivery_status
    row = db.execute(select(count(LeaveRequest).label("leaveRequests"),
        count(WorkShift).label("workShifts"),
        count(CoverageAlert, CoverageAlert.status == "open").label("openCoverageAlerts"),
        count(ShiftInvitation, ShiftInvitation.status == "pending").label("pendingInvitations"),
        count(NotificationEvent).label("notifications"),
        count(NotificationEvent, status.in_(["PENDING", "SENDING"])).label("pendingNotifications"),
        count(NotificationEvent, status.in_(["FAILED", "UNKNOWN"])).label("failedNotifications"))).mappings().one()
    return {"data": dict(row)}
