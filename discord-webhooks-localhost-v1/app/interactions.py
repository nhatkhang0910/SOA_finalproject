"""Signed Discord buttons and modals, acknowledged before synchronous business work."""
import json
import os
import re
import time
from dataclasses import dataclass, field
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import leaves, staffing
from app.common import one
from app.models import CoverageAlert, LeaveRequest, ShiftInvitation
from app.schemas import Approve, Body, InvitationInput, Reject

router = APIRouter(prefix="/discord")
SNOWFLAKE = re.compile(r"[0-9]{1,24}")
CUSTOM_ID = re.compile(r"soa:(leave|invitation|coverage):(approve|reject|accept|decline|invite):([a-f0-9-]{36}):([1-9][0-9]{0,9})")
ACTIONS = {"leave": {"approve", "reject"}, "invitation": {"accept", "decline"}, "coverage": {"invite"}}


@dataclass(frozen=True)
class BotSettings:
    application_id: str
    public_key: str
    token: str = field(repr=False)
    guild_id: str
    channel_id: str
    role_ids: frozenset[str]
    leave_channel_id: str = ""
    staffing_channel_id: str = ""
    shift_invitation_channel_id: str = ""
    leave_category_id: str = ""
    shift_invitation_category_id: str = ""

    @classmethod
    def from_env(cls):
        return cls(*(os.getenv("DISCORD_" + key, "").strip() for key in (
            "APPLICATION_ID", "PUBLIC_KEY", "BOT_TOKEN", "GUILD_ID", "CHANNEL_ID")),
            frozenset(x.strip() for x in os.getenv("DISCORD_OPERATOR_ROLE_IDS", "").split(",") if x.strip()),
            *(os.getenv("DISCORD_" + key, "").strip() for key in (
                "LEAVE_CHANNEL_ID",
                "STAFFING_CHANNEL_ID", "SHIFT_INVITATION_CHANNEL_ID", "LEAVE_CATEGORY_ID",
                "SHIFT_INVITATION_CATEGORY_ID")))

    @property
    def ready(self):
        return bool(re.fullmatch(r"[0-9a-fA-F]{64}", self.public_key)
                    and re.fullmatch(r"[A-Za-z0-9._-]{1,256}", self.token)
                    and all(SNOWFLAKE.fullmatch(x) for x in (self.application_id, self.guild_id, self.channel_id))
                    and self.role_ids and self.guild_id not in self.role_ids
                    and all(SNOWFLAKE.fullmatch(x) for x in self.role_ids))


def private_message(content):
    return JSONResponse({"type": 4, "data": {"content": content, "flags": 64,
                                             "allowed_mentions": {"parse": []}}})


def rejection_modal(custom_id):
    return JSONResponse({"type": 9, "data": {
        "custom_id": custom_id, "title": "Từ chối đơn xin nghỉ", "components": [{
            "type": 18, "label": "Lý do từ chối", "component": {
                "type": 4, "custom_id": "reason", "style": 2,
                "required": True, "min_length": 1, "max_length": 1024}}]}})


def modal_value(data, custom_id="reason"):
    reasons = []
    components = data.get("components")
    if not isinstance(components, list) or len(components) > 5:
        raise ValueError
    for wrapper in components:
        if not isinstance(wrapper, dict):
            raise ValueError
        items = [wrapper.get("component")] if wrapper.get("type") == 18 else wrapper.get("components", [])
        if not isinstance(items, list) or len(items) > 5:
            raise ValueError
        for item in items:
            if isinstance(item, dict) and item.get("type") == 4 and item.get("custom_id") == custom_id:
                reasons.append(item.get("value"))
    if len(reasons) != 1 or not isinstance(reasons[0], str):
        raise ValueError
    return reasons[0]


def discord_response(request, method, path, payload, *, acknowledge=False):
    # Only fixed Discord API paths built from validated IDs/tokens reach this function.
    timeout = httpx.Timeout(0.8, connect=0.7) if acknowledge else httpx.Timeout(3, connect=2)
    try:
        with httpx.Client(transport=getattr(request.app.state, "interaction_transport", None),
                          timeout=timeout, trust_env=False, follow_redirects=False) as client:
            with client.stream(method, "https://discord.com/api/v10/" + path, json=payload) as response:
                return response.status_code in (200, 204)
    except httpx.RequestError:
        return False


def process(request, payload, kind, action, resource_id, version, body, actor):
    settings = request.app.state.discord_bot
    callback = f"interactions/{payload['id']}/{payload['token']}/callback"
    if not discord_response(request, "POST", callback, {"type": 5, "data": {"flags": 64}}, acknowledge=True):
        # An ambiguous/duplicate ACK is never permission to mutate the business data.
        raise HTTPException(503, "Discord chưa xác nhận tương tác; dữ liệu chưa được thay đổi.")
    try:
        engine = request.app.state.engine
        if engine is None:
            raise HTTPException(503, "Chưa cấu hình cơ sở dữ liệu.")
        with Session(engine) as db:
            model = {"leave": LeaveRequest, "invitation": ShiftInvitation, "coverage": CoverageAlert}[kind]
            row = one(db, model, resource_id)
            stored_channel = row.discord_channel_id or settings.channel_id
            if (row.discord_transport != "bot" or row.discord_message_id != payload["message"]["id"]
                    or payload["channel_id"] != stored_channel):
                raise HTTPException(409, "Thẻ Discord không khớp với bản ghi nghiệp vụ.")
            is_operator = bool(settings.role_ids.intersection(payload["member"]["roles"]))
            user_id = payload["member"]["user"]["id"]
            if kind == "invitation" and row.invitee_discord_user_id != user_id:
                raise HTTPException(403, "Chỉ nhân viên được mời mới được phản hồi lời mời nhận ca.")
            if kind != "invitation" and not is_operator:
                raise HTTPException(403, "Bạn không có quyền xử lý nghiệp vụ này.")
            from app.auth import employee_code, employee_for
            employee = employee_for(db, user_id)
            actor = f"{employee.full_name[:64]} ({employee_code(employee)}; Discord:{user_id})"
            if kind == "leave":
                body = body.model_copy(update={"reviewerName": actor})
            shift_id = row.shift_id if kind == "coverage" else None
            db.rollback()  # End the binding read before shared mutate() starts its transaction.
            key = uuid5(NAMESPACE_URL, f"discord-interaction:{settings.application_id}:{payload['id']}")
            if kind == "leave":
                result = leaves.decide(db, request, resource_id, body, key,
                                       "approved" if action == "approve" else "rejected",
                                       body.reasonForRejection if action == "reject" else None,
                                       expected_version=version)
            elif kind == "invitation":
                result = staffing.respond_invitation(db, request, resource_id, body, key,
                                                     "accepted" if action == "accept" else "declined",
                                                     actor_user_id=user_id, expected_version=version)
            elif kind == "coverage":
                result = staffing.invite_employee(db, request, shift_id, body, key, actor=actor,
                                                 alert_id=resource_id, expected_version=version)
            content = f"Đã ghi nhận trạng thái {result['data']['status']}. Giao Discord: {result['notification']['status']}."
            if kind == "coverage":
                content = (f"Đã tạo lời mời cho {result['data']['inviteeName']}. "
                           f"Giao Discord: {result['notification']['status']}. "
                           "Nhân viên dùng nút Nhận ca hoặc Từ chối trên thẻ lời mời.")
            if kind == "leave" and action == "approve":
                staffing_context = result["data"].get("staffingContext", {})
                if staffing_context.get("shifts"):
                    shortage = staffing_context["shortage"]
                    content += (f" Các ca liên quan đang thiếu tổng cộng {shortage} người; xem cảnh báo điều phối."
                                if shortage else " Các ca liên quan vẫn đủ người trực.")
    except HTTPException as error:
        content = error.detail
        from app.auth import ONBOARDING_REQUIRED, public_base_url
        if error.status_code == 409 and error.detail == ONBOARDING_REQUIRED:
            content += f" Mở {public_base_url() or 'ứng dụng web'} để hoàn tất hồ sơ nhân viên."
    except SQLAlchemyError:
        content = "Cơ sở dữ liệu tạm thời không khả dụng. Kiểm tra trạng thái trên web trước khi thử lại."
    path = f"webhooks/{settings.application_id}/{payload['token']}/messages/@original"
    discord_response(request, "PATCH", path, {"content": content, "allowed_mentions": {"parse": []}})
    return Response(status_code=202)


@router.post("/interactions", include_in_schema=False)
async def interaction(request: Request):
    settings = request.app.state.discord_bot
    timestamp = request.headers.get("X-Signature-Timestamp", "")
    signature = request.headers.get("X-Signature-Ed25519", "")
    if not re.fullmatch(r"[0-9]{1,12}", timestamp) or not re.fullmatch(r"[0-9a-fA-F]{128}", signature):
        raise HTTPException(401, "Chữ ký Discord không hợp lệ.")
    if abs(time.time() - int(timestamp)) > 300:
        raise HTTPException(401, "Tương tác Discord đã hết hạn.")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", settings.public_key):
        raise HTTPException(503, "Chưa cấu hình ứng dụng Discord.")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 65536:
            raise HTTPException(413, "Tương tác quá lớn.")
        chunks.append(chunk)
    raw = b"".join(chunks)
    try:
        VerifyKey(bytes.fromhex(settings.public_key)).verify(timestamp.encode() + raw, bytes.fromhex(signature))
    except (BadSignatureError, ValueError):
        raise HTTPException(401, "Chữ ký Discord không hợp lệ.") from None
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Tương tác không hợp lệ.") from None
    if not isinstance(payload, dict):
        raise HTTPException(400, "Tương tác không hợp lệ.")
    if payload.get("type") == 1:
        return JSONResponse({"type": 1})
    member = payload.get("member")
    roles = member.get("roles") if isinstance(member, dict) else None
    if (not settings.ready or payload.get("application_id") != settings.application_id
            or payload.get("guild_id") != settings.guild_id
            or not isinstance(roles, list) or not all(isinstance(x, str) for x in roles)):
        return private_message("Bạn không có quyền xử lý tại server/kênh này.")
    try:
        user = member["user"]
        user_id = user["id"]
        if not isinstance(user_id, str) or not SNOWFLAKE.fullmatch(user_id):
            raise ValueError
        name = user.get("global_name") or user.get("username") or "Người dùng"
        if not isinstance(name, str):
            raise ValueError
        actor = f"{name[:80]} (Discord:{user_id})"
        data = payload["data"]
        custom = data["custom_id"]
        match = CUSTOM_ID.fullmatch(custom) if isinstance(custom, str) else None
        if not match:
            raise ValueError
        kind, action, resource, revision = match.groups()
        resource_id, version = UUID(resource), int(revision)
        if kind != "invitation" and not settings.role_ids.intersection(roles):
            return private_message("Bạn không có quyền xử lý tại server/kênh này.")
        if action not in ACTIONS[kind] or payload.get("type") not in (3, 5):
            raise ValueError
        if payload["type"] == 3 and data.get("component_type") != (5 if kind == "coverage" else 2):
            raise ValueError
        if payload["type"] == 5 and (kind, action) != ("leave", "reject"):
            raise ValueError
        for value in (payload["id"], payload["message"]["id"], payload["channel_id"]):
            if not isinstance(value, str) or not SNOWFLAKE.fullmatch(value):
                raise ValueError
        if payload["message"].get("channel_id", payload["channel_id"]) != payload["channel_id"]:
            raise ValueError
        if not isinstance(payload["token"], str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,256}", payload["token"]):
            raise ValueError
        if kind == "coverage":
            values = data.get("values")
            if (not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str)
                    or not SNOWFLAKE.fullmatch(values[0])):
                raise ValueError
            body = InvitationInput(inviteeDiscordUserId=values[0], inviteeName="Nhân viên được chọn")
        elif kind == "leave" and action == "reject":
            if payload["type"] == 3:
                return rejection_modal(custom)
            body = Reject(reviewerName=actor, reasonForRejection=modal_value(data))
        else:
            body = Approve(reviewerName=actor) if kind == "leave" else Body()
    except (KeyError, TypeError, ValueError, ValidationError):
        return private_message("Thao tác không hợp lệ; chọn đúng một nhân viên hoặc nhập lý do từ chối 1–1024 ký tự.")
    return await run_in_threadpool(process, request, payload, kind, action, resource_id, version, body, actor)
