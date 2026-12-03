from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Query, Request
from pydantic.alias_generators import to_camel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CoverageAlert, LeaveRequest, NotificationEvent, ShiftInvitation

IdemKey = Annotated[UUID, Header(alias="Idempotency-Key")]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]
HIDDEN = {"scope", "idempotency_key", "payload_hash", "retry_keys", "lease_token",
          "lease_until", "lease_event_id", "uncertain_post", "discord_transport"}


def session_for(request: Request):
    engine = request.app.state.engine
    if engine is None:
        raise HTTPException(503, "Chưa cấu hình cơ sở dữ liệu.")
    with Session(engine) as session:
        yield session


DB = Annotated[Session, Depends(session_for)]


def record(row):
    data = {("employeeID" if col.key == "employee_id" else to_camel(col.key)): getattr(row, col.key)
            for col in row.__table__.columns if col.key not in HIDDEN}
    if isinstance(row, NotificationEvent) and row.delivery_status != row.status:
        data.update(status="UNKNOWN", lastErrorCode="LEASE_EXPIRED")
    return data


def business_channel(discord, kind):
    if getattr(discord, "business_transport", "webhook") != "bot":
        return None
    return discord.channel_for(kind) if hasattr(discord, "channel_for") else getattr(discord, "bot_channel_id", None)


def one(db, model, id, *, lock=False):
    item = db.get(model, id, with_for_update=lock or None, populate_existing=lock)
    if item is None:
        raise HTTPException(404, "Không tìm thấy bản ghi.")
    return item


def page_of(db, query, page, page_size, render=record):
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items = db.scalars(query.offset((page-1)*page_size).limit(page_size))
    return {"data": [render(item) for item in items], "page": page, "pageSize": page_size,
            "total": total}


def target_of(db, event, *, lock=False):
    for model, id in ((LeaveRequest, event.leave_request_id),
                      (CoverageAlert, event.coverage_alert_id), (ShiftInvitation, event.shift_invitation_id)):
        if id is not None:
            return one(db, model, id, lock=lock)
    return None


def embed(title, description, fields, source):
    return {"allowed_mentions": {"parse": []}, "embeds": [
        {"title": title, "description": description, "fields": fields, "footer": {"text": source}}
    ]}


def business_event(row, target_field, kind, title, description, actor, fields):
    payload = embed(title, description, [
        {"name": key, "value": str(value), "inline": False} for key, value in fields
    ], "soa-seminar")
    if row.discord_transport == "bot":
        payload["components"] = []
        if row.status == "pending":
            actions = {
                "leave": [("approve", "Duyệt", 3), ("reject", "Từ chối", 4)],
                "invitation": [("accept", "Nhận ca", 3), ("decline", "Từ chối", 4)],
            }[kind]
            payload["components"] = [{"type": 1, "components": [
                {"type": 2, "style": style, "label": label,
                 "custom_id": f"soa:{kind}:{action}:{row.id}:{row.version}"}
                for action, label, style in actions
            ]}]
    return NotificationEvent(type=kind, title=title, description=description, actor=actor,
                             source="soa-seminar", payload=payload, business_version=row.version,
                             **{target_field: row.id})
