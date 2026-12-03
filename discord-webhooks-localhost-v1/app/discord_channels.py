"""Private Discord channel provisioning with fail-closed reconciliation."""

from dataclasses import dataclass
import math
import re
import time
from uuid import UUID

import httpx
from fastapi import HTTPException


SNOWFLAKE = re.compile(r"[0-9]{1,24}\Z")
TOKEN = re.compile(r"[!-~]+\Z")
VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
EMBED_LINKS = 1 << 14
READ_MESSAGE_HISTORY = 1 << 16
MEMBER_ALLOW = str(VIEW_CHANNEL | SEND_MESSAGES | READ_MESSAGE_HISTORY)
BOT_ALLOW = str(VIEW_CHANNEL | SEND_MESSAGES | EMBED_LINKS | READ_MESSAGE_HISTORY)


@dataclass(frozen=True)
class ChannelResult:
    status: str
    channel_id: str | None = None
    error_code: str | None = None


def _snowflake(value) -> bool:
    return isinstance(value, str) and bool(SNOWFLAKE.fullmatch(value))


def _valid_bot(client) -> bool:
    return (isinstance(client.bot_token, str) and bool(TOKEN.fullmatch(client.bot_token))
            and _snowflake(client.application_id))


def _safe_http_error():
    return HTTPException(status_code=503, detail="Discord membership unavailable")


def _request(client, http, method, url, *, deadline, json=None):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None, {}, None, "DISCORD_TIMEOUT"
    timeout = httpx.Timeout(min(3.0, max(0.1, remaining / 4)), connect=min(2.0, max(0.1, remaining / 4)))
    try:
        with http.stream(method, url, headers={"Authorization": f"Bot {client.bot_token}"},
                         json=json, timeout=timeout) as response:
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                if time.monotonic() >= deadline:
                    return response.status_code, dict(response.headers), None, "DISCORD_TIMEOUT"
                size += len(chunk)
                if size > 262144:
                    return response.status_code, dict(response.headers), None, "DISCORD_INVALID_RESPONSE"
                chunks.append(chunk)
            body = b"".join(chunks)
            if not body:
                payload = None
            else:
                try:
                    payload = httpx.Response(response.status_code, content=body).json()
                except (ValueError, TypeError):
                    payload = None
            return response.status_code, dict(response.headers), payload, None
    except httpx.TimeoutException:
        return None, {}, None, "DISCORD_TIMEOUT"
    except httpx.RequestError:
        return None, {}, None, "DISCORD_CONNECTION_ERROR"


def _retry_after(headers, payload):
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
        if value is None and isinstance(payload, dict):
            value = payload.get("retry_after")
        delay = float(value)
        if not math.isfinite(delay) or delay < 0:
            raise ValueError
        return delay
    except (ValueError, TypeError, OverflowError):
        return None


def _expected_overwrites(client, owner_id):
    expected = {
        (client.guild_id, 0): ("0", str(VIEW_CHANNEL)),
        (owner_id, 1): (MEMBER_ALLOW, "0"),
        (client.application_id, 1): (BOT_ALLOW, "0"),
    }
    expected.update({(role_id, 0): (MEMBER_ALLOW, "0") for role_id in client.operator_role_ids})
    return expected


def _privacy_matches(client, channel, owner_id):
    overwrites = channel.get("permission_overwrites")
    if not isinstance(overwrites, list):
        return False
    expected = _expected_overwrites(client, owner_id)
    actual = {}
    for overwrite in overwrites:
        if (not isinstance(overwrite, dict) or not _snowflake(overwrite.get("id"))
                or type(overwrite.get("type")) is not int or overwrite["type"] not in (0, 1)):
            return False
        key = (overwrite["id"], overwrite.get("type"))
        if key in actual:
            return False
        actual[key] = (str(overwrite.get("allow", "0")), str(overwrite.get("deny", "0")))
    return actual == expected


def _channel_matches(client, channel, marker, category_id, owner_id):
    if not isinstance(channel, dict) or channel.get("topic") != marker:
        return False
    if "guild_id" in channel and channel["guild_id"] != client.guild_id:
        return False
    return (type(channel.get("type")) is int and channel["type"] == 0 and channel.get("parent_id") == category_id
            and _snowflake(channel.get("id")) and _privacy_matches(client, channel, owner_id))


def _member(client, user_id):
    if not (_valid_bot(client) and _snowflake(client.guild_id) and _snowflake(user_id)):
        raise _safe_http_error()
    deadline = time.monotonic() + 10
    url = f"https://discord.com/api/v10/guilds/{client.guild_id}/members/{user_id}"
    with httpx.Client(transport=client.transport, follow_redirects=False, trust_env=False) as http:
        status, _, payload, error = _request(client, http, "GET", url, deadline=deadline)
    if status == 404:
        return None
    if error or status is None or not 200 <= status < 300:
        raise _safe_http_error()
    if not isinstance(payload, dict):
        raise _safe_http_error()
    member = payload.get("user")
    if not isinstance(member, dict) or member.get("id") != user_id:
        raise _safe_http_error()
    return payload


def member_exists(client, user_id):
    return _member(client, user_id) is not None


def join_member(client, user_id, access_token):
    if (not (_valid_bot(client) and _snowflake(client.guild_id) and _snowflake(user_id))
            or not isinstance(access_token, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,512}", access_token)):
        raise _safe_http_error()
    url = f"https://discord.com/api/v10/guilds/{client.guild_id}/members/{user_id}"
    with httpx.Client(transport=client.transport, follow_redirects=False, trust_env=False) as http:
        status, _, _, error = _request(client, http, "PUT", url, deadline=time.monotonic()+10,
                                       json={"access_token": access_token})
    if error or status not in (201, 204):
        raise HTTPException(503, "Không thể thêm bạn vào server Discord. Hãy thử đăng nhập lại; "
                            "nếu vẫn lỗi, nhờ quản trị kiểm tra bot và quyền CREATE_INSTANT_INVITE.")
    member = _member(client, user_id)
    if member is None:
        raise HTTPException(403, "Chưa xác minh được tư cách thành viên server Discord. Hãy đăng nhập lại.")
    if member.get("pending"):
        raise HTTPException(403, "Vui lòng mở https://discord.com/channels/"+client.guild_id+
                            " để chấp nhận nội quy server Discord, rồi đăng nhập lại.")


def member_roles(client, user_id):
    member = _member(client, user_id)
    if member is None:
        return None
    roles = member.get("roles")
    if not isinstance(roles, list) or not all(_snowflake(role) for role in roles):
        raise _safe_http_error()
    return frozenset(roles)


def provision_case_channel(client, kind, case_id, owner_id, *, reconcile_only=False):
    if kind not in ("leave", "invitation"):
        return ChannelResult("FAILED", error_code="DISCORD_CONFIGURATION")
    try:
        case_uuid = UUID(str(case_id))
    except (ValueError, TypeError, AttributeError):
        return ChannelResult("FAILED", error_code="DISCORD_INVALID_CASE_ID")
    category_id = client.case_category_for(kind)
    roles = client.operator_role_ids
    if not (_valid_bot(client) and _snowflake(client.guild_id) and _snowflake(category_id)
            and _snowflake(owner_id) and isinstance(roles, (tuple, list)) and bool(roles)
            and all(_snowflake(role) and role != client.guild_id for role in roles)):
        return ChannelResult("FAILED", error_code="DISCORD_CONFIGURATION")
    prefix = "nghi" if kind == "leave" else "ca-thay"
    return _provision_channel(client, f"soa-{kind}:{case_uuid}", f"{prefix}-{case_uuid}",
                              category_id, owner_id, reconcile_only=reconcile_only)


def _provision_channel(client, marker, name, category_id, owner_id, *, reconcile_only):
    # A failed listing has no create side effect; only a prior ambiguous POST must stay unknown.
    list_failure = "UNKNOWN" if reconcile_only else "FAILED"
    deadline = time.monotonic() + 10
    url = f"https://discord.com/api/v10/guilds/{client.guild_id}/channels"
    with httpx.Client(transport=client.transport, follow_redirects=False, trust_env=False) as http:
        status, headers, payload, error = _request(client, http, "GET", url, deadline=deadline)
        if error or status is None:
            return ChannelResult(list_failure, error_code=error or "DISCORD_INVALID_RESPONSE")
        if status == 429:
            delay = _retry_after(headers, payload)
            if delay is None or delay + 4 >= deadline - time.monotonic():
                return ChannelResult(list_failure, error_code="DISCORD_RATE_LIMITED")
            time.sleep(delay)
            status, headers, payload, error = _request(client, http, "GET", url, deadline=deadline)
        if error or status is None:
            return ChannelResult(list_failure, error_code=error or "DISCORD_INVALID_RESPONSE")
        if not 200 <= status < 300:
            return ChannelResult(list_failure, error_code=f"DISCORD_HTTP_{status}")
        if not isinstance(payload, list):
            return ChannelResult(list_failure, error_code="DISCORD_INVALID_RESPONSE")
        candidates = [item for item in payload if isinstance(item, dict) and item.get("topic") == marker]
        if len(candidates) > 1:
            return ChannelResult("UNKNOWN", error_code="DISCORD_CHANNEL_AMBIGUOUS")
        if candidates:
            match = candidates[0]
            return (ChannelResult("READY", match["id"]) if _channel_matches(client, match, marker, category_id, owner_id)
                    else ChannelResult("UNKNOWN", error_code="DISCORD_CHANNEL_MISMATCH"))
        if reconcile_only:
            return ChannelResult("UNKNOWN", error_code="DISCORD_CHANNEL_NOT_FOUND")

        body = {
            "name": name, "type": 0, "parent_id": category_id, "topic": marker,
            "permission_overwrites": [
                {"id": client.guild_id, "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
                {"id": owner_id, "type": 1, "allow": MEMBER_ALLOW, "deny": "0"},
                *({"id": role_id, "type": 0, "allow": MEMBER_ALLOW, "deny": "0"} for role_id in client.operator_role_ids),
                {"id": client.application_id, "type": 1, "allow": BOT_ALLOW, "deny": "0"},
            ],
        }
        for attempt in (1, 2):
            status, headers, payload, error = _request(client, http, "POST", url, deadline=deadline, json=body)
            if error or status is None:
                return ChannelResult("UNKNOWN", error_code=error or "DISCORD_INVALID_RESPONSE")
            if status == 429:
                delay = _retry_after(headers, payload)
                if attempt == 1 and delay is not None and delay + 4 < deadline - time.monotonic():
                    time.sleep(delay)
                    continue
                return ChannelResult("FAILED", error_code="DISCORD_RATE_LIMITED")
            if not 200 <= status < 300:
                return ChannelResult("UNKNOWN" if status >= 500 else "FAILED", error_code=f"DISCORD_HTTP_{status}")
            if _channel_matches(client, payload, marker, category_id, owner_id):
                return ChannelResult("READY", payload["id"])
            return ChannelResult("UNKNOWN", error_code="DISCORD_INVALID_RESPONSE")
    return ChannelResult("UNKNOWN", error_code="DISCORD_INVALID_RESPONSE")
