"""Bounded Discord HTTP transport; never expose credential-bearing exceptions."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
import logging
import re
import time

import httpx
from app.discord_channels import ChannelResult
from app.discord_channels import member_exists as _member_exists
from app.discord_channels import join_member as _join_member
from app.discord_channels import member_roles as _member_roles
from app.discord_channels import provision_case_channel as _provision_case_channel

# HTTP client logs include the webhook token in the request URL.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


@dataclass(frozen=True)
class DeliveryResult:
    status: str
    message_id: str | None = None
    error_code: str | None = None
    retry_after_at: datetime | None = None
    attempts: int = 0


def _valid_payload(payload: dict) -> bool:
    content = payload.get("content", "")
    embeds = payload.get("embeds", [])
    if not isinstance(content, str) or len(content) > 2000:
        return False
    if not isinstance(embeds, list) or len(embeds) > 10 or not (content or embeds):
        return False
    if "flags" in payload and (
        not isinstance(payload["flags"], int) or payload["flags"] & (1 << 15)
    ):
        return False
    components = payload.get("components", [])
    if not isinstance(components, list) or len(components) > 5:
        return False
    for row in components:
        if not isinstance(row, dict) or row.get("type") != 1:
            return False
        buttons = row.get("components")
        if not isinstance(buttons, list) or not 1 <= len(buttons) <= 5:
            return False
        if len(buttons) == 1 and isinstance(buttons[0], dict) and buttons[0].get("type") == 5:
            select = buttons[0]
            custom_id = select.get("custom_id")
            if not isinstance(custom_id, str) or not 1 <= len(custom_id) <= 100:
                return False
            placeholder = select.get("placeholder", "")
            if not isinstance(placeholder, str) or len(placeholder) > 150:
                return False
            if any(type(select.get(key, 1)) is not int or select.get(key, 1) != 1
                   for key in ("min_values", "max_values")):
                return False
            if "disabled" in select and not isinstance(select["disabled"], bool):
                return False
            continue
        for button in buttons:
            if not isinstance(button, dict) or button.get("type") != 2:
                return False
            style = button.get("style")
            if not isinstance(style, int) or style not in (1, 2, 3, 4):
                return False
            label = button.get("label", "")
            if not isinstance(label, str) or not 1 <= len(label) <= 80:
                return False
            custom_id = button.get("custom_id")
            if not isinstance(custom_id, str) or not 1 <= len(custom_id) <= 100 or "url" in button:
                return False
    total = 0
    for embed in embeds:
        if not isinstance(embed, dict):
            return False
        for key, limit in (("title", 256), ("description", 4096)):
            value = embed.get(key, "")
            if not isinstance(value, str) or len(value) > limit:
                return False
            total += len(value)
        fields = embed.get("fields", [])
        if not isinstance(fields, list) or len(fields) > 25:
            return False
        for field in fields:
            if not isinstance(field, dict):
                return False
            for key, limit in (("name", 256), ("value", 1024)):
                value = field.get(key)
                if not isinstance(value, str) or not value or len(value) > limit:
                    return False
                total += len(value)
        for key, text_key, limit in (("footer", "text", 2048), ("author", "name", 256)):
            section = embed.get(key, {})
            if not isinstance(section, dict):
                return False
            value = section.get(text_key, "")
            if not isinstance(value, str) or len(value) > limit:
                return False
            total += len(value)
    return total <= 6000


class DiscordClient:
    def __init__(
        self,
        webhook_url: str,
        *,
        bot_token: str = "",
        bot_channel_id: str = "",
        guild_id: str = "",
        operator_role_ids: tuple[str, ...] = (),
        application_id: str = "",
        business_channels: dict[str, str] | None = None,
        case_categories: dict[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.webhook_url = webhook_url
        self.bot_token = bot_token
        self.bot_channel_id = bot_channel_id
        self.guild_id = guild_id
        self.operator_role_ids = operator_role_ids
        self.application_id = application_id
        self.business_channels = dict(business_channels) if isinstance(business_channels, dict) else business_channels
        self.case_categories = dict(case_categories) if isinstance(case_categories, dict) else case_categories
        self.transport = transport

    @property
    def business_transport(self) -> str:
        configured = (
            isinstance(self.bot_token, str)
            and bool(re.fullmatch(r"[!-~]+", self.bot_token))
            and isinstance(self.bot_channel_id, str)
            and bool(re.fullmatch(r"[0-9]{1,24}", self.bot_channel_id))
        )
        return "bot" if configured else "webhook"

    def channel_for(self, kind: str) -> str:
        if isinstance(self.business_channels, dict) and kind in self.business_channels:
            return self.business_channels[kind]
        return self.bot_channel_id

    def case_category_for(self, kind: str) -> str:
        if kind in ("leave", "invitation") and isinstance(self.case_categories, dict):
            return self.case_categories.get(kind, "")
        return ""

    def member_exists(self, user_id: str) -> bool:
        return _member_exists(self, user_id)

    def join_member(self, user_id: str, access_token: str) -> None:
        _join_member(self, user_id, access_token)

    def member_roles(self, user_id: str) -> frozenset[str] | None:
        return _member_roles(self, user_id)

    def provision_case_channel(self, kind, case_id, owner_id, *, reconcile_only=False) -> ChannelResult:
        return _provision_case_channel(self, kind, case_id, owner_id, reconcile_only=reconcile_only)

    def send(
        self,
        payload: dict,
        *,
        message_id: str | None = None,
        via: str = "webhook",
        channel_id: str | None = None,
    ) -> DeliveryResult:
        if via not in ("webhook", "bot"):
            return DeliveryResult("FAILED", error_code="DISCORD_CONFIGURATION")
        if via == "bot":
            destination = self.bot_channel_id if channel_id is None else channel_id
            if (not isinstance(self.bot_token, str) or not re.fullmatch(r"[!-~]+", self.bot_token)
                    or not isinstance(destination, str) or not re.fullmatch(r"[0-9]{1,24}", destination)):
                return DeliveryResult("FAILED", error_code="DISCORD_CONFIGURATION")
            base = f"https://discord.com/api/v10/channels/{destination}/messages"
            request_headers = {"Authorization": f"Bot {self.bot_token}"}
        else:
            try:
                url = httpx.URL(self.webhook_url)
            except (httpx.InvalidURL, TypeError):
                return DeliveryResult("FAILED", error_code="DISCORD_CONFIGURATION")
            if (
                url.scheme != "https"
                or url.host != "discord.com"
                or url.port not in (None, 443)
                or url.userinfo
                or url.query
                or url.fragment
                or not re.fullmatch(r"/api(?:/v\d+)?/webhooks/\d+/[A-Za-z0-9._-]+/?", url.path)
            ):
                return DeliveryResult("FAILED", error_code="DISCORD_CONFIGURATION")
            base = str(url).rstrip("/")
            request_headers = {}
        if not isinstance(payload, dict) or not _valid_payload(payload):
            return DeliveryResult("FAILED", error_code="DISCORD_INVALID_PAYLOAD")
        if message_id is not None and not re.fullmatch(r"\d{1,24}", message_id):
            return DeliveryResult("FAILED", error_code="DISCORD_INVALID_MESSAGE_ID")

        if message_id:
            target = f"{base}/{message_id}" if via == "bot" else f"{base}/messages/{message_id}"
        else:
            target = f"{base}?wait=true" if via == "webhook" else base
        mentions = payload.get("allowed_mentions")
        allowed_mentions = {"parse": []}
        if (via == "bot" and isinstance(mentions, dict) and set(mentions) == {"parse", "users"}
                and mentions["parse"] == [] and isinstance(mentions["users"], list)
                and len(mentions["users"]) == 1 and isinstance(mentions["users"][0], str)
                and re.fullmatch(r"[0-9]{1,24}", mentions["users"][0])):
            # Invitation cards may notify one verified invitee; freeform and role mentions stay disabled.
            allowed_mentions["users"] = mentions["users"]
        body = {**payload, "allowed_mentions": allowed_mentions}
        deadline = time.monotonic() + 10
        with httpx.Client(transport=self.transport, follow_redirects=False, trust_env=False) as client:
            for attempt in (1, 2):
                remaining = deadline - time.monotonic()
                try:
                    with client.stream(
                        "PATCH" if message_id else "POST",
                        target,
                        headers=request_headers,
                        json=body,
                        timeout=httpx.Timeout(min(3.0, max(0.1, remaining / 4)), connect=min(2, max(0.1, remaining / 4))),
                    ) as streamed:
                        chunks, size = [], 0
                        for chunk in streamed.iter_bytes():
                            if time.monotonic() >= deadline:
                                return DeliveryResult("UNKNOWN", message_id, "DISCORD_TIMEOUT", attempts=attempt)
                            size += len(chunk)
                            if size > 262144:
                                return DeliveryResult("UNKNOWN", message_id, "DISCORD_INVALID_RESPONSE", attempts=attempt)
                            chunks.append(chunk)
                        headers = {"Retry-After": streamed.headers["Retry-After"]} if "Retry-After" in streamed.headers else {}
                        response = httpx.Response(streamed.status_code, headers=headers, content=b"".join(chunks))
                except httpx.TimeoutException:
                    return DeliveryResult("UNKNOWN", message_id, "DISCORD_TIMEOUT", attempts=attempt)
                except httpx.RequestError:
                    return DeliveryResult("UNKNOWN", message_id, "DISCORD_CONNECTION_ERROR", attempts=attempt)

                if response.status_code == 429:
                    try:
                        delay = float(response.headers.get("Retry-After") or response.json()["retry_after"])
                        if not math.isfinite(delay) or delay < 0:
                            raise ValueError
                    except (ValueError, TypeError, KeyError, OverflowError):
                        return DeliveryResult("FAILED", message_id, "DISCORD_RATE_LIMITED", attempts=attempt)
                    try:
                        retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
                    except OverflowError:
                        return DeliveryResult("FAILED", message_id, "DISCORD_RATE_LIMITED", attempts=attempt)
                    if attempt == 1 and delay + 4 < deadline - time.monotonic():
                        time.sleep(delay)
                        continue
                    return DeliveryResult("FAILED", message_id, "DISCORD_RATE_LIMITED", retry_at, attempt)
                if not response.is_success:
                    status = "UNKNOWN" if response.status_code >= 500 else "FAILED"
                    return DeliveryResult(status, message_id, f"DISCORD_HTTP_{response.status_code}", attempts=attempt)
                try:
                    actual_id = response.json()["id"]
                    if not isinstance(actual_id, str) or not re.fullmatch(r"\d{1,24}", actual_id):
                        raise ValueError
                    if message_id and actual_id != message_id:
                        raise ValueError
                except (ValueError, TypeError, KeyError):
                    return DeliveryResult("UNKNOWN", message_id, "DISCORD_INVALID_RESPONSE", attempts=attempt)
                return DeliveryResult("SENT", actual_id, attempts=attempt)
        raise AssertionError("delivery loop must return")
