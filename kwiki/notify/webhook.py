"""The Webhook side of a telling: a signed HTTPS POST, for the systems that consume the events
of a knowledge base without anyone reading a card.

The body is the summary alone — schema, ids, the counts of what happened, the links that follow
— never a document's words, a decision's note, a prompt, a stack or a token. It is signed with
the target's own secret, over the timestamp and the raw bytes as sent: a receiver that knows the
secret knows the message is ours and whole, and a receiver that does not knows nothing. Each
sending signs anew — the timestamp moves, the signature with it — while the event id and the
body stay as they were, so a retry is the same telling twice, not a new one.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from ..channels.base import DeliveryError
from .settings import Target
from .summaries import Message

SCHEMA_VERSION = 1
TIMEOUT = httpx.Timeout(15.0)  # the connect and the answer, both bounded

REASON_ROOM = 80  # characters of a failure's reason, as a code — one line, nothing of a stack


def reason_code(error: str) -> str:
    """A failure's reason as a receiver may see it: the first line, said shortly — no path, no
    stack, nothing the run said beyond what the failure was."""
    lines = str(error or "").splitlines()
    said = " ".join(lines[:1]).strip()
    return said[:REASON_ROOM]


def body_of(message: Message, public_url: str = "") -> bytes:
    """The telling as an event body: the schema, its own id, when it happened, what it stands on,
    the counts of what it is about, and — when an address is named — the links that follow. A
    failure carries its attempt and its reason code; a rollback may carry no run."""
    body = {
        "schema_version": SCHEMA_VERSION,
        "event_id": message.event_id,
        "occurred_at": message.at,
        "knowledge_revision": message.revision or "",
        "run_id": message.run_id or "",
        "events": [{"type": event["type"], "count": event["count"]} for event in message.events],
    }
    if message.kind == "failure":
        body["attempt"] = message.attempt
        body["reason"] = reason_code(message.error)
    if message.test:
        body["test"] = True
    if public_url:
        base = public_url.rstrip("/")
        links = {}
        for event in message.events:
            if event["type"] == "conflict.added" and message.revision:
                links["added"] = f"{base}/#/conflicts/added/{message.revision}"
            elif event["type"] == "decision.stale":
                links["review"] = f"{base}/#/conflicts/all/live"
            elif event["type"] == "build.failed" and message.run_id:
                links["report"] = f"{base}/#/runs/{message.run_id}"
        if links:
            body["links"] = links  # a class the target did not take has no entry either
    import json
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def signature_of(secret: str, timestamp: str, body: bytes) -> str:
    """The signature of one sending: the target's own secret, over the timestamp, a period, and
    the raw bytes as sent."""
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def checked(url: str) -> str:
    """The address as it may be sent to: the deployment's own, and still looked at — HTTPS, no
    credentials in it, no address of the machine itself or of a private network behind it. An
    address that fails the look says how."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https":
        raise DeliveryError(f"webhook 地址必须是 HTTPS：{parts.scheme or '（空）'}", permanent=True)
    if parts.username or parts.password:
        raise DeliveryError("webhook 地址不能携带凭据", permanent=True)
    if not parts.hostname:
        raise DeliveryError("webhook 地址没有主机名", permanent=True)
    try:
        address = ipaddress.ip_address(parts.hostname)
    except ValueError:
        return url  # a name: resolved by the client, the deployment vouches for it
    if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
        raise DeliveryError(f"webhook 地址指向本机或内网：{parts.hostname}", permanent=True)
    return url


class WebhookSender:
    """Sends tellings as signed POSTs. Redirects are not followed — the address is the one the
    deployment named, and nowhere else. A 2xx is a success; a rate limit or a trouble on the far
    side is worth waiting out, and anything else is told as permanent. A network fault may have
    landed after the receiver's own work — nothing here promises exactly once, only the same
    telling, signed anew, when it is tried again."""

    def __init__(self, *, client=None, when=time.time):
        self._client = client  # an httpx.AsyncClient shape; built per send when none is given
        self._when = when

    async def send(self, target: Target, message: Message, public_url: str = "") -> None:
        url = checked(target.url)
        body = body_of(message, public_url)
        timestamp = str(int(self._when()))
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "X-Kwiki-Timestamp": timestamp,
            "X-Kwiki-Signature": signature_of(target.secret, timestamp, body),
        }
        mine = self._client is None
        client = self._client or httpx.AsyncClient(follow_redirects=False, timeout=TIMEOUT)
        try:
            reply = await client.post(url, content=body, headers=headers)
        except httpx.HTTPError as exc:  # the road, not the receiver: worth another try
            raise DeliveryError(f"webhook 无法到达：{type(exc).__name__}") from exc
        finally:
            if mine:
                await client.aclose()
        if 200 <= reply.status_code < 300:
            return
        if reply.status_code == 429 or reply.status_code >= 500:
            wait = None
            asked = reply.headers.get("retry-after")
            if asked and asked.replace(".", "", 1).isdigit():
                wait = float(asked)
            raise DeliveryError(f"webhook 应答 {reply.status_code}", retry_after=wait)
        if 300 <= reply.status_code < 400:
            raise DeliveryError(f"webhook 应答 {reply.status_code}（不跟随重定向）", permanent=True)
        raise DeliveryError(f"webhook 应答 {reply.status_code}", permanent=True)


__all__ = ["WebhookSender", "body_of", "checked", "reason_code", "signature_of"]
