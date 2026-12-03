"""Discord login, guild enrollment and employee identity with revocable sessions."""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import unicodedata
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Employee, now

router = APIRouter()
LOGIN_COOKIE = "soa_discord_login"
SESSION_COOKIE = "soa_customer"
COOKIE_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
USER_ID = re.compile(r"[0-9]{1,24}")
ONBOARDING_REQUIRED = "Vui lòng hoàn tất họ tên nhân viên trước khi sử dụng nghiệp vụ."


def public_base_url():
    try:
        url = httpx.URL(os.getenv("PUBLIC_BASE_URL", ""))
        if (not url.host or url.userinfo or url.query or url.fragment or url.path not in ("", "/")
                or not (url.scheme == "https" or (url.scheme == "http" and url.host in ("localhost", "127.0.0.1", "::1")))):
            return ""
        return str(url).rstrip("/")
    except httpx.InvalidURL:
        return ""


def configured(request):
    return bool(public_base_url() and USER_ID.fullmatch(request.app.state.discord_bot.application_id))


def session_hash(value):
    return hashlib.sha256(value.encode()).hexdigest() if value and COOKIE_TOKEN.fullmatch(value) else None


def engine_for(request):
    if request.app.state.engine is None:
        raise HTTPException(503, "Cơ sở dữ liệu đăng nhập chưa sẵn sàng.")
    return request.app.state.engine


def employee_code(employee):
    return f"NV-{employee.id:06d}"


def employee_for(db, user_id):
    employee = db.scalar(select(Employee).where(Employee.discord_user_id == user_id))
    if employee is None or not employee.full_name:
        raise HTTPException(409, ONBOARDING_REQUIRED)
    return employee


def ensure_employee(db, user_id):
    employee = db.scalar(select(Employee).where(Employee.discord_user_id == user_id))
    if employee is None:
        db.execute(insert(Employee).values(discord_user_id=user_id)
                   .on_conflict_do_nothing(index_elements=[Employee.discord_user_id]))
        employee = db.scalar(select(Employee).where(Employee.discord_user_id == user_id))
    return employee


def current_identity(request):
    key = session_hash(request.cookies.get(SESSION_COOKIE))
    if key is None:
        return None
    from app.models import CustomerSession
    with Session(engine_for(request)) as db, db.begin():
        row = db.get(CustomerSession, key)
        if row is None or row.expires_at <= now() or not row.user_id:
            return None
        employee = ensure_employee(db, row.user_id)
        return {"id": row.user_id, "displayName": employee.full_name or row.display_name,
                "employeeId": employee_code(employee), "fullName": employee.full_name, "csrfToken": row.csrf_token}


def require_signed_in(request: Request):
    identity = current_identity(request)
    if identity is None:
        raise HTTPException(401, "Vui lòng đăng nhập Discord.")
    return identity


def require_session_write(request: Request):
    identity = require_signed_in(request)
    supplied = request.headers.get("X-CSRF-Token", "")
    origin = request.headers.get("Origin")
    if (not supplied or not secrets.compare_digest(supplied.encode(), identity["csrfToken"].encode())
            or (origin is not None and origin != public_base_url())):
        raise HTTPException(403, "Phiên thao tác không hợp lệ. Hãy tải lại trang.")
    return identity


def require_customer(request: Request):
    identity = require_signed_in(request)
    if not identity["fullName"]:
        raise HTTPException(409, ONBOARDING_REQUIRED)
    return identity


def require_customer_write(request: Request):
    identity = require_session_write(request)
    if not identity["fullName"]:
        raise HTTPException(409, ONBOARDING_REQUIRED)
    return identity


def is_operator(request, identity):
    settings = request.app.state.discord_bot
    if (not USER_ID.fullmatch(settings.guild_id) or not settings.role_ids
            or settings.guild_id in settings.role_ids
            or not all(USER_ID.fullmatch(role) for role in settings.role_ids)):
        raise HTTPException(503, "Chưa cấu hình quyền Operator Discord.")
    roles = request.app.state.discord.member_roles(identity["id"])
    return roles is not None and bool(settings.role_ids.intersection(roles))


def require_operator(request: Request):
    identity = (require_customer(request) if request.method in ("GET", "HEAD", "OPTIONS")
                else require_customer_write(request))
    if not is_operator(request, identity):
        raise HTTPException(403, "Tài khoản Discord cần role Operator để quản trị.")
    return identity


def set_cookie(response, name, value, seconds):
    response.set_cookie(name, value, max_age=seconds, httponly=True,
                        secure=public_base_url().startswith("https://"), samesite="lax", path="/")


def discord_json(request, method, path, **kwargs):
    try:
        with httpx.Client(transport=getattr(request.app.state, "auth_transport", None),
                          timeout=httpx.Timeout(3, connect=2), trust_env=False, follow_redirects=False) as client:
            deadline = time.monotonic() + 8
            with client.stream(method, "https://discord.com/" + path, **kwargs) as response:
                if response.status_code >= 500 or response.status_code == 429:
                    raise HTTPException(503, "Discord tạm thời chưa sẵn sàng. Hãy đăng nhập lại.")
                if response.status_code != 200:
                    raise HTTPException(400, "Không xác minh được phiên Discord. Hãy đăng nhập lại.")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 32768 or time.monotonic() > deadline:
                        raise HTTPException(503, "Phản hồi đăng nhập Discord không hợp lệ.")
                    chunks.append(chunk)
                result = json.loads(b"".join(chunks))
                if not isinstance(result, dict):
                    raise ValueError
                return result
    except (httpx.RequestError, ValueError):
        raise HTTPException(503, "Không kết nối được dịch vụ đăng nhập Discord.") from None


@router.get("/auth/me")
def me(request: Request):
    identity = current_identity(request)
    if identity is None:
        return {"authenticated": False,
                "loginEnabled": configured(request), "isOperator": False}
    return {"authenticated": True,
            "user": {key: identity[key] for key in ("id", "displayName", "employeeId", "fullName")},
            "csrfToken": identity["csrfToken"],
            "loginEnabled": configured(request), "isOperator": bool(identity["fullName"]) and is_operator(request, identity),
            "onboardingRequired": not bool(identity["fullName"]),
            "guildUrl": "https://discord.com/channels/"+request.app.state.discord_bot.guild_id}


class EmployeeProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fullName: str

    @field_validator("fullName")
    @classmethod
    def valid_name(cls, value):
        if any(unicodedata.category(char).startswith("C") for char in value):
            raise ValueError("Họ tên không được chứa ký tự điều khiển.")
        value = " ".join(value.split())
        if not 2 <= len(value) <= 128:
            raise ValueError("Họ tên phải có từ 2 đến 128 ký tự.")
        return value


@router.post("/auth/profile")
def complete_profile(data: EmployeeProfileInput, request: Request, identity=Depends(require_session_write)):
    with Session(engine_for(request)) as db, db.begin():
        employee = db.scalar(select(Employee).where(Employee.discord_user_id == identity["id"]).with_for_update())
        if employee.full_name is not None and employee.full_name != data.fullName:
            raise HTTPException(409, "Họ tên nhân viên đã được xác nhận và không thể thay đổi tại đây.")
        employee.full_name = data.fullName
    return me(request)


@router.get("/auth/discord/login")
def login(request: Request):
    if not configured(request):
        raise HTTPException(503, "Chưa cấu hình đăng nhập Discord.")
    from app.models import CustomerSession
    token, state, verifier = (secrets.token_urlsafe(n) for n in (32, 32, 64))
    with Session(engine_for(request)) as db, db.begin():
        db.execute(delete(CustomerSession).where(CustomerSession.expires_at <= now()))
        previous = session_hash(request.cookies.get(LOGIN_COOKIE))
        if previous:
            db.execute(delete(CustomerSession).where(CustomerSession.key_hash == previous,
                                                     CustomerSession.user_id.is_(None)))
        db.add(CustomerSession(key_hash=session_hash(token), expires_at=now()+timedelta(minutes=10),
                               oauth_state=state, pkce_verifier=verifier))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urlencode({"response_type": "code", "client_id": request.app.state.discord_bot.application_id,
                       "scope": "identify guilds.join", "redirect_uri": public_base_url()+"/auth/discord/callback",
                       "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    response = RedirectResponse("https://discord.com/oauth2/authorize?"+query, status_code=303)
    set_cookie(response, LOGIN_COOKIE, token, 600)
    return response


@router.get("/auth/discord/callback")
def callback(request: Request, state: str = "", code: str = "", iss: str | None = None, error: str | None = None):
    if not configured(request) or (iss is not None and iss != "https://discord.com"):
        raise HTTPException(400, "Nguồn đăng nhập Discord không hợp lệ.")
    key = session_hash(request.cookies.get(LOGIN_COOKIE))
    if not key or not state or len(state) > 128 or not code or len(code) > 1024 or error:
        raise HTTPException(400, "Phiên đăng nhập không hợp lệ. Hãy bắt đầu lại.")
    from app.models import CustomerSession
    with Session(engine_for(request)) as db, db.begin():
        pending = db.get(CustomerSession, key, with_for_update=True)
        if (pending is None or pending.expires_at <= now() or not pending.oauth_state
                or not secrets.compare_digest(state.encode(), pending.oauth_state.encode()) or not pending.pkce_verifier):
            raise HTTPException(400, "Phiên đăng nhập không hợp lệ. Hãy bắt đầu lại.")
        verifier = pending.pkce_verifier
        pending.oauth_state = pending.pkce_verifier = None
    credentials = discord_json(request, "POST", "api/oauth2/token", data={
        "grant_type": "authorization_code", "client_id": request.app.state.discord_bot.application_id,
        "code": code, "redirect_uri": public_base_url()+"/auth/discord/callback", "code_verifier": verifier})
    access_token = credentials.get("access_token")
    if (not isinstance(access_token, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,512}", access_token)
            or str(credentials.get("token_type", "")).lower() != "bearer"
            or not {"identify", "guilds.join"}.issubset(str(credentials.get("scope", "")).split())):
        raise HTTPException(503, "Phản hồi đăng nhập Discord không hợp lệ.")
    profile = discord_json(request, "GET", "api/v10/users/@me", headers={"Authorization": "Bearer "+access_token})
    user_id = profile.get("id")
    display_name = profile.get("global_name") or profile.get("username")
    if (not isinstance(user_id, str) or not USER_ID.fullmatch(user_id)
            or not isinstance(display_name, str) or not display_name.strip()):
        raise HTTPException(503, "Không lấy được tài khoản Discord.")
    request.app.state.discord.join_member(user_id, access_token)
    active_token = secrets.token_urlsafe(32)
    with Session(engine_for(request)) as db, db.begin():
        ensure_employee(db, user_id)
        previous = session_hash(request.cookies.get(SESSION_COOKIE))
        db.execute(delete(CustomerSession).where(CustomerSession.key_hash.in_([key, previous] if previous else [key])))
        db.add(CustomerSession(key_hash=session_hash(active_token), expires_at=now()+timedelta(hours=8),
                               user_id=user_id, display_name=display_name.strip()[:128], csrf_token=secrets.token_urlsafe(32)))
    response = RedirectResponse(public_base_url()+"/#business/leave", status_code=303)
    set_cookie(response, SESSION_COOKIE, active_token, 8*3600)
    response.delete_cookie(LOGIN_COOKIE, path="/")
    return response


@router.post("/auth/logout")
def logout(request: Request):
    require_session_write(request)
    from app.models import CustomerSession
    with Session(engine_for(request)) as db, db.begin():
        db.execute(delete(CustomerSession).where(CustomerSession.key_hash == session_hash(request.cookies.get(SESSION_COOKIE))))
    from fastapi.responses import JSONResponse
    response = JSONResponse({"message": "Đã đăng xuất."})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response
