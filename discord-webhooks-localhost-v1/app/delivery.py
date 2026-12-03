"""Commit a business event, claim a short delivery lease, then call Discord outside PostgreSQL."""
import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, text

from app.common import one, record, target_of
from app.discord_channels import ChannelResult
from app.models import LeaveRequest, NotificationEvent, ShiftInvitation, now

LEASE = timedelta(seconds=60)


def fingerprint(body):
    normalized = json.dumps(body if isinstance(body, dict) else body.model_dump(mode="json"), ensure_ascii=False, sort_keys=True,
                            separators=(",", ":"))
    return hashlib.sha256(normalized.encode()).hexdigest()


def duplicate_conflict():
    return HTTPException(409, "Idempotency-Key đã được dùng với nội dung khác.")


def mutate(db, request, key, scope, body, operation, *, authorize=None):
    digest = fingerprint(body)
    with db.begin():
        # Lock even when no event row exists yet, so concurrent first use runs once.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:identifier, 0))"),
                   {"identifier": f"{scope}:{key}"})
        if authorize is not None:
            authorize()
        event = db.scalar(select(NotificationEvent).where(NotificationEvent.scope == scope,
                                                           NotificationEvent.idempotency_key == key))
        replay = event is not None
        if replay:
            if event.payload_hash != digest:
                raise duplicate_conflict()
        else:
            event = operation()
            event.idempotency_key, event.scope, event.payload_hash = key, scope, digest
            db.add(event)
            db.flush()
        event_id = event.id
    if not replay:
        send_event(db, request.app.state.discord, event_id)
    return result(db, event_id)


def result(db, event_id, *, event_data=False):
    event = one(db, NotificationEvent, event_id)
    target = None if event_data else target_of(db, event)
    data = record(target if target is not None else event)
    history = record(event)
    return {"message": "Đã ghi nhận.", "data": data, "notification": {
        "eventId": event.id, "status": history["status"], "discordMessageId": event.discord_message_id,
        "attemptCount": event.attempt_count, "lastErrorCode": history["lastErrorCode"],
        "retryAfterAt": event.retry_after_at}}


def locked_pair(db, event_id):
    # Every delivery path locks the business row before any event row.
    event = one(db, NotificationEvent, event_id)
    target = target_of(db, event, lock=True)
    event = one(db, NotificationEvent, event_id, lock=True)
    return event, target


def clear_lease(event, target):
    event.lease_token = event.lease_until = None
    if target is not None:
        target.lease_token = target.lease_until = target.lease_event_id = None


def private_case_kind(target):
    if isinstance(target, (LeaveRequest, ShiftInvitation)) and target.channel_provisioning != "NONE":
        return "leave" if isinstance(target, LeaveRequest) else "invitation"
    return None


def expire_lease(db, owner, target, event, timestamp):
    if owner.lease_token is None or owner.lease_until > timestamp:
        return
    old = one(db, NotificationEvent, target.lease_event_id, lock=True) if target is not None else event
    old.status, old.last_error_code = "UNKNOWN", "LEASE_EXPIRED"
    if target is not None and target.discord_message_id is None:
        if target.discord_channel_id is None and private_case_kind(target):
            target.channel_provisioning = "UNKNOWN"
        else:
            target.uncertain_post = True
    clear_lease(old, target)


def claim(db, event_id, key, retry):
    event, target = locked_pair(db, event_id)
    owner = target if target is not None else event
    timestamp = now()
    expire_lease(db, owner, target, event, timestamp)
    if retry is not None:
        digest = fingerprint(retry)
        previous = event.retry_keys.get(str(key))
        if previous:
            if previous != digest:
                raise duplicate_conflict()
            return None, None

    # If the original request is still in progress, its completion owns the outcome.
    if owner.lease_token is not None:
        return None, "Đang gửi thông báo." if retry is not None else None

    if target is not None and target.version != event.business_version:
        event.status = "SUPERSEDED"
    elif event.status == "SENT":
        return None, "Thông báo đã được gửi." if retry is not None else None
    elif event.retry_after_at and event.retry_after_at > timestamp:
        return None, "Discord yêu cầu chờ trước khi thử lại." if retry is not None else None
    else:
        if target is not None and target.uncertain_post:
            event.status = "UNKNOWN"
            event.last_error_code = event.last_error_code or "PRIOR_POST_UNKNOWN"
        case_kind = private_case_kind(target)
        needs_channel = case_kind is not None and target.discord_channel_id is None
        channel_only_unknown = needs_channel and not target.uncertain_post
        if event.status == "UNKNOWN" and not channel_only_unknown and (retry is None or not retry.confirmUnknown):
            return None, "Cần xác nhận nguy cơ gửi trùng." if retry is not None else None
        token = uuid4()
        event.lease_token, event.lease_until = token, timestamp + LEASE
        if target is not None:
            target.lease_token, target.lease_until, target.lease_event_id = token, event.lease_until, event.id
        event.status, event.last_attempt_at = "SENDING", timestamp
        event.last_error_code = event.retry_after_at = None
        event.attempt_count += 1
        # Only a matching current version reaches this immutable rendering of that version.
        via = target.discord_transport if target is not None else "webhook"
        work = {"token": token, "payload": event.payload, "message_id": owner.discord_message_id,
                "via": via, "channel_id": target.discord_channel_id if target is not None else None,
                "case_kind": case_kind, "case_id": target.id if case_kind else None,
                "owner_id": (target.employee_discord_user_id if case_kind == "leave"
                             else target.invitee_discord_user_id if case_kind == "invitation"
                             else None),
                "reconcile_only": bool((case_kind and not needs_channel)
                                       or needs_channel and target.channel_provisioning in ("UNKNOWN", "CREATING"))}
        if needs_channel:
            target.channel_provisioning = "CREATING"
        if retry is not None:
            event.retry_keys = {**event.retry_keys, str(key): digest}
        return work, None

    if retry is not None:
        event.retry_keys = {**event.retry_keys, str(key): digest}
    return None, None


def send_event(db, discord, event_id, *, key=None, retry=None):
    with db.begin():
        work, conflict = claim(db, event_id, key, retry)
    if conflict:
        raise HTTPException(409, conflict)
    if work is None:
        return
    token, message_id = work["token"], work["message_id"]
    if work["case_kind"] is not None:
        if work["via"] != "bot" or not work["owner_id"]:
            channel = ChannelResult("FAILED", error_code="DISCORD_CONFIGURATION")
        else:
            channel = discord.provision_case_channel(work["case_kind"], work["case_id"], work["owner_id"],
                                                     reconcile_only=work["reconcile_only"])
        if channel.status == "READY" and work["channel_id"] is not None and channel.channel_id != work["channel_id"]:
            channel = ChannelResult("UNKNOWN", error_code="DISCORD_CHANNEL_MISMATCH")
        with db.begin():
            event, target = locked_pair(db, event_id)
            if target.lease_token != token or event.lease_token != token:
                return
            target.channel_provisioning = channel.status
            if channel.status == "READY" and channel.channel_id:
                target.discord_channel_id = work["channel_id"] = channel.channel_id
            else:
                event.status = channel.status if channel.status in ("FAILED", "UNKNOWN") else "UNKNOWN"
                event.last_error_code = channel.error_code or "DISCORD_CHANNEL_UNAVAILABLE"
                if work["reconcile_only"] or target.channel_provisioning == "READY":
                    target.channel_provisioning = "UNKNOWN"
                clear_lease(event, target)
                return
    routing = {"via": work["via"]} if work["via"] == "bot" else {}
    if work["channel_id"] is not None:
        routing["channel_id"] = work["channel_id"]
    response = discord.send(work["payload"], message_id=message_id, **routing)
    with db.begin():
        event, target = locked_pair(db, event_id)
        owner = target if target is not None else event
        if owner.lease_token != token or event.lease_token != token:
            return
        event.status = response.status
        event.last_error_code, event.retry_after_at = response.error_code, response.retry_after_at
        event.attempt_count += response.attempts - 1
        if target is not None and message_id is None and response.status == "UNKNOWN":
            target.uncertain_post = True
        if response.status == "SENT":
            event.discord_message_id = response.message_id or message_id
            if target is not None:
                # A newer business revision may already exist while this POST was in flight.
                target.discord_message_id = event.discord_message_id
                target.uncertain_post = False
        clear_lease(event, target)
