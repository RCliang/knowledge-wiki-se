"""The Feishu side of a telling: a card in a maintainer's direct message.

The sending is the answering bot's own — the same app, the same card shape, the same client the
bot's long connection carries — but it stands on its own: a plain client built for the sending,
with nothing received. A service that only notifies, with the answering bot switched off, still
tells its maintainers; a service that only answers never builds a client here.

The card says what changed as counts and entries, and where to look: links built on the public
address the configuration names — each route segment encoded as the front end takes it — or, when
no address is named, the version and the run spelled out in plain words, and no domain guessed.
"""
from __future__ import annotations

from urllib.parse import quote

from .. import bot as bots
from ..channels.base import DeliveryError
from .settings import Target
from .summaries import Message

BUSY = ("11232", "99991400")  # the codes Feishu answers a rate limit with: worth waiting out


def _line(text: str) -> dict:
    return {"tag": "markdown", "content": text}


def _routes(base: str, message: Message) -> list[tuple[str, str]]:
    """The links a maintainer follows, as the message has the grounds for: the new conflicts of
    this publication, the decisions to look at again, the report of the run. Each route segment
    is encoded on its own, as the front end's router takes it."""
    def at(path: str, *segments: str) -> str:
        return f"{base}/#/{path}/" + "/".join(quote(str(segment), safe="") for segment in segments)

    links = []
    counts = {event["type"]: event["count"] for event in message.events}
    if message.kind == "publish":
        if counts.get("conflict.added"):
            links.append(("查看本次新增", at("conflicts", "added", message.revision)))
        if counts.get("decision.stale"):
            links.append(("前往复核", at("conflicts", "all", "live")))
    if message.run_id:
        links.append(("查看构建报告", at("runs", message.run_id)))
    return links


def _titled(message: Message) -> str:
    counts = {event["type"]: event["count"] for event in message.events}
    if message.kind == "failure":
        title = "构建未发布" + (f"（第 {message.attempt} 次尝试）" if message.attempt > 1 else "")
    else:
        said = []
        if counts.get("conflict.added"):
            said.append(f"{counts['conflict.added']} 条新增冲突")
        if counts.get("decision.stale"):
            said.append(f"{counts['decision.stale']} 条裁决待复核")
        heading = "、".join(said)
        title = (f"版本回滚 · {heading}" if message.rollback else f"知识库更新 · {heading}") if heading else "知识库更新"
    return f"【测试】{title}" if message.test else title


def card_of(message: Message, public_url: str = "") -> dict:
    """The card a telling leaves in a direct message. The summary mode shows the counts and the
    entries; the issues a card in detail has room for say their titles and their links. What the
    message does not carry is not guessed, and what has no address to link to is spelled out in
    words instead."""
    counts = {event["type"]: event["count"] for event in message.events}
    body, entries = [], []

    if message.kind == "failure":
        body.append(f"本次构建未发布{('：' + message.error) if message.error else ''}。")
        body.append("当前仍提供上次成功发布的知识。")
    else:
        said = []
        if message.changed_documents:
            said.append(f"本次更新 {message.changed_documents} 篇文档")
        if message.removed:
            said.append(f"已确认消除 {message.removed} 条冲突")
        if message.returned:
            said.append(f"{message.returned} 条冲突重新出现")
        if message.missing:
            said.append(f"{message.missing} 条依据不足")
        if said:
            body.append("，".join(said) + "。")
        for issue in message.stale:  # the room the card had, the decisions first
            entries.append(_line(f"**待复核**　{issue['topic']}（原裁决依据已变化，请对照最新原文）"))
        for issue in message.added:
            entries.append(_line(f"**新增**　{issue['topic']}"))

    marks = [message.revision, message.run_id, message.at]
    body.append(" · ".join(f"{mark}" for mark in marks if mark))
    colour = {"failure": "red", "publish": "orange" if message.rollback else "blue"}[message.kind]

    if public_url:
        links = _routes(public_url.rstrip("/"), message)
        if links:
            body.append(" · ".join(f"[{text}]({url})" for text, url in links))
    elements = ([_line("\n".join(part for part in body if part))] if body else []) + entries
    if not elements:
        elements = [_line(_titled(message))]
    return bots.card(_titled(message), colour, elements)


class FeishuSender:
    """Sends tellings as Feishu cards, as the same app the answering bot answers with — the
    credentials read from the sync settings, a client built for the sending alone. The receiving
    connection is never involved: nothing is opened, nothing is received."""

    def __init__(self, credentials):
        self._credentials = credentials  # () -> (app_id, app_secret) of the app that notifies

    async def send(self, target: Target, message: Message, public_url: str = "") -> None:
        """Places the card in the maintainer's direct message, keyed by the telling's own id: a
        retry of the same telling costs no second card. What Feishu will not take is told as a
        delivery error — a rate limit worth waiting out, anything else permanent."""
        transport = bots.LongConnection(*self._credentials())
        try:
            await transport.send(card_of(message, public_url), target.recipient, key=message.event_id)
        except RuntimeError as exc:  # the bot's own wording: "Feishu would not take the card: …"
            reason = " ".join(str(exc).split())
            permanent = not any(code in reason for code in BUSY)
            raise DeliveryError(reason, permanent=permanent) from exc


__all__ = ["FeishuSender", "card_of"]
