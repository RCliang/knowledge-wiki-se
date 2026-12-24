"""Answering what is sent to the Feishu bot in a private chat.

The service keeps one long connection to Feishu open through the official SDK, so it needs no
address that Feishu could call. A question arriving there is answered as one asked on the page is,
in the same queue, and the card sent for it is rewritten as the answer goes on: looking, waiting,
then the answer with its sources, or why there is none.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import lark_oapi as lark
import lark_oapi.ws.client as ws_client
from lark_oapi.api.im.v1 import (CreateMessageRequestBody, CreateMessageRequest, PatchMessageRequestBody,
                                 PatchMessageRequest)
from lark_oapi.ws.exception import ClientException

from .query import clip_history, unanswered

log = logging.getLogger(__name__)

TITLE_ROOM = 60  # characters of a question its card has room to name
ANSWER_ROOM = 6000  # of an answer: Feishu takes no card over 30 KB
KEPT_MESSAGES = 500  # messages remembered as answered, since Feishu sends one again when not sure it was taken
IDLE = 12 * 3600  # seconds without a question before a chat's earlier ones are let go of

# A citation as the answering agent writes it. The page turns each into the document it names.
CITED = re.compile(r"\[source:\s*([a-z0-9-]+)\s*(?:\|[^\]]*)?\]", re.I)
WIKILINK = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")  # a page named in an answer
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
ROW = re.compile(r"^\s*\|.*\|\s*$")
DIVIDER = {"tag": "hr"}


@dataclass(frozen=True)
class Asked:
    """A question as it reached the bot."""
    question: str
    chat: str  # the private chat it was asked in
    asker: str  # who asked, as Feishu names them
    message: str  # Feishu's id of the message


def asked_of(data) -> Asked | None:
    """The question in an event the bot was sent, or None when there is none to answer: the message is
    not from a private chat, is not text, is not from a person, or says nothing."""
    event = getattr(data, "event", None)
    message, sender = getattr(event, "message", None), getattr(event, "sender", None)
    sender_id = getattr(sender, "sender_id", None)
    if (message is None or sender is None or sender_id is None or sender_id.open_id is None
            or message.chat_type != "p2p" or message.message_type != "text" or sender.sender_type != "user"):
        return None
    try:
        text = json.loads(message.content or "{}").get("text", "")
    except ValueError:
        return None
    text = text.strip()
    return Asked(text, message.chat_id, sender_id.open_id, message.message_id) if text else None


def title_of(question: str) -> str:
    question = " ".join(question.split())
    return question if len(question) <= TITLE_ROOM else question[:TITLE_ROOM - 1] + "…"


def for_card(markdown: str) -> str:
    """An answer as the markdown of a card can show it: a heading becomes a bold line, a table stays
    in a code block the card would otherwise leave out, and a page an answer links to is named
    plainly. A code block is left as it is."""
    out, table, code = [], False, False
    lines = markdown.split("\n")
    for index, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            if table:
                out.append("```")  # the table ends where the block begins
                table = False
            code = not code
            out.append(line)
            continue
        if code:
            out.append(line)
            continue
        # A row is one of a table while one is going on, or when the next line says how wide its columns are.
        next_is_rule = (index + 1 < len(lines) and ROW.match(lines[index + 1])
                        and set(lines[index + 1].strip()) <= set("|-: "))
        row = bool(ROW.match(line)) and (table or next_is_rule)
        if row and not table:
            out.append("```")
        elif not row and table:
            out.append("```")
        table = row
        if not row:
            heading = HEADING.match(line)
            if heading:
                line = f"**{heading.group(1)}**"
            line = WIKILINK.sub(lambda linked: linked.group(2) or linked.group(1).strip(), line)
        out.append(line)
    if table:
        out.append("```")
    return "\n".join(out)


def _line(text: str) -> dict:
    return {"tag": "markdown", "content": text}


def card(title: str, colour: str, elements: list) -> dict:
    """A card as Feishu takes them: a title with a colour, and markdown and dividers."""
    return {"schema": "2.0", "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": title}, "template": colour},
            "body": {"elements": elements}}


def looking(question: str) -> dict:
    return card(title_of(question), "blue", [_line("正在查…")])


def waiting(question: str, ahead: int) -> dict:
    said = f"排队中，前面还有 {ahead} 个问题。" if ahead else "正在等前面的问题答完…"
    return card(title_of(question), "orange", [_line(said)])


def unbuilt(question: str) -> dict:
    return card(title_of(question), "orange", [_line("知识库还没有构建，现在回答不了。"),
                                                _line("请维护知识库的人在网页里先构建一次。")])


def failed(question: str, reason: str) -> dict:
    reason = " ".join(reason.split())[:200]
    return card(title_of(question), "red", [_line(f"没有答上来：{reason}"),
                                             _line("可以稍后再问一次。总是这样的话，请维护知识库的人看一下服务的日志。")])


def _took(seconds) -> str:
    if seconds is None:
        return ""
    if seconds < 1:
        return "用时不到 1 秒"
    if seconds < 60:
        return f"用时 {seconds:.0f} 秒"
    return f"用时 {int(seconds // 60)} 分 {int(seconds % 60):02d} 秒"


def answered(question: str, answer: str, sources: list, pages: list, public_url: str = "",
             seconds=None, steps: int = 0, conflicts: tuple = (), decisions: tuple = (),
             pages_note: str = "") -> dict:
    """The card an answer leaves: the answer with its citations numbered, the documents cited, and the
    pages it names that the web pages can open. `conflicts` and `decisions` are lines, already said
    as a reader may take them, of what the answer stands among; `pages_note` names what the page
    links open, when they open the wiki as it now stands rather than the version answered from."""
    public_url = public_url.rstrip("/")
    if len(answer) > ANSWER_ROOM:
        answer = answer[:ANSWER_ROOM] + "\n\n（回答太长，卡片里只放得下前面这一部分。）"
    place = {source["doc_slug"]: n for n, source in enumerate(sources, 1)}

    def number(cited) -> str:
        slug = cited.group(1)
        base_slug = re.sub(r"-part\d+$", "", slug)
        return f"[{place.get(slug) or place.get(base_slug) or '?'}]"

    text = for_card(CITED.sub(number, answer))
    elements = [_line(text)] if text.strip() else []
    if sources:
        listed = []
        for n, source in enumerate(sources, 1):
            name = str(source.get("title") or source["doc_slug"])
            listed.append(f"[{n}] [{name}]({source['url']})" if source.get("url") else f"[{n}] {name}")
        elements += [DIVIDER, _line("**出处**\n" + "\n".join(listed))]
    if pages:
        named = [f"[{Path(path).stem}]({public_url}/#/wiki/{quote(path)})" if public_url else Path(path).stem
                 for path in pages]
        heading = "**提到的页面**" + (f"（{pages_note}）" if pages_note else "")
        elements += [DIVIDER, _line(heading + "\n" + " · ".join(named))]
    if conflicts:
        elements += [DIVIDER, _line("**未决冲突**\n" + "\n".join(conflicts))]
    if decisions:
        elements += [DIVIDER, _line("**已裁决**\n" + "\n".join(decisions))]
    footer = " · ".join(part for part in (_took(seconds), f"{steps} 步" if steps else "",
                                         f"[在网页里提问]({public_url}/#/query)" if public_url else "") if part)
    if footer:
        elements.append(_line(f"<font color='grey'>{footer}</font>"))
    colour = "grey" if unanswered(answer) else "green"
    return card(title_of(question), colour, elements)


class Unanswered(Exception):
    """A question that got no answer, and why."""


class Seen:
    """The messages dealt with lately. Feishu sends a message again when it is not sure it was taken,
    and each is answered once."""

    def __init__(self, room: int = KEPT_MESSAGES):
        self._ids: OrderedDict[str, None] = OrderedDict()
        self._room = room

    def take(self, message: str) -> bool:
        """False when the message has been taken already."""
        if message in self._ids:
            return False
        self._ids[message] = None
        while len(self._ids) > self._room:
            self._ids.popitem(last=False)
        return True

    def give_back(self, message: str) -> None:
        """A message that was taken and yet not answered: it may well come again."""
        self._ids.pop(message, None)


class Conversations:
    """What was asked and answered in each private chat, for a follow-up to be read in context.
    In memory: gone when the service restarts."""

    def __init__(self, idle: float = IDLE, clock=time.monotonic):
        self._turns: dict[str, list[dict]] = {}
        self._asked_at: dict[str, float] = {}
        self._idle, self._clock = idle, clock

    def history(self, chat: str, turns: int, chars: int) -> list[dict]:
        self._forget()
        return clip_history(self._turns.get(chat, []), turns, chars)

    def remember(self, chat: str, question: str, answer: str, keep: int) -> None:
        self._forget()
        turns = self._turns.get(chat, []) + [{"question": question, "answer": answer}]
        self._turns[chat] = turns[-keep:] if keep > 0 else []
        self._asked_at[chat] = self._clock()

    def clear(self) -> None:
        self._turns.clear()
        self._asked_at.clear()

    def _forget(self) -> None:
        """Lets go of the chats that have been quiet for longer than `idle`."""
        idle = [chat for chat, asked_at in self._asked_at.items() if self._clock() - asked_at > self._idle]
        for chat in idle:
            self._turns.pop(chat, None)
            self._asked_at.pop(chat, None)


class LongConnection:
    """What reaches Feishu: one long connection the service opens itself, through the official SDK,
    and the calls that send a card and rewrite one."""

    def __init__(self, app_id: str, app_secret: str):
        self.app_id, self.app_secret = app_id, app_secret
        self.api = lark.Client.builder().app_id(app_id).app_secret(app_secret).build()
        self.loop = self.thread = self.client = None
        self.refused = None  # why Feishu would not take the connection, once it would not
        self.stopping = False
        self._opening = threading.Lock()

    def start(self, receive) -> None:
        """Opens the connection, on a loop of its own, and returns at once. `receive` is called there
        with each message the bot is sent."""
        self.loop = asyncio.new_event_loop()
        ws_client.loop = self.loop  # the SDK's client takes over the loop its module keeps
        self.thread = threading.Thread(target=self._run, args=(self._handler(receive),), name="kwiki-feishu-bot",
                                       daemon=True)
        self.thread.start()

    def _handler(self, receive):
        """What the SDK's dispatcher is given: the messages the bot is sent, handed over at once."""
        return lark.EventDispatcherHandler.builder("", "").register_p2_im_message_receive_v1(
            lambda data: self._take(receive, data)).build()

    def _take(self, receive, data) -> None:
        try:
            receive(data)
        except Exception:
            # Nothing may fail here: Feishu waits three seconds for each message, then sends it again.
            log.exception("the Feishu bot could not take up a message")

    def _run(self, handler) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            with self._opening:
                if self.stopping:
                    return
                self.client = lark.ws.Client(self.app_id, self.app_secret, event_handler=handler,
                                             log_level=lark.LogLevel.WARNING)
            self.client.start()  # for as long as the connection stands; it finds its way back after a break
        except ClientException as exc:
            self.refused = exc
            log.error("Feishu would not take the bot's connection: %s", exc)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self.stopping:
                self.refused = exc
                log.error("the Feishu bot's connection ended: %s", exc)
        finally:
            left = [task for task in asyncio.all_tasks(self.loop) if not task.done()]
            for task in left:
                task.cancel()
            self.loop.run_until_complete(asyncio.gather(*left, return_exceptions=True))
            self.loop.close()

    def stop(self) -> None:
        """Puts the connection away and waits for its loop to end."""
        loop, thread = self.loop, self.thread
        if loop is None or thread is None or not thread.is_alive():
            return
        with self._opening:
            self.stopping = True
            client = self.client
        if client is not None:
            try:
                # The SDK's client cannot be stopped; closing what it holds open is how the SDK's own
                # higher layer puts one away. The loop is stopped from here, outside it.
                asyncio.run_coroutine_threadsafe(client._disconnect(), loop).result(timeout=10)
            except Exception as exc:
                log.debug("the Feishu bot's connection was already gone: %s", exc)
        try:
            loop.call_soon_threadsafe(loop.stop)
        except RuntimeError:
            pass  # ended already
        thread.join(timeout=10)

    def state(self) -> dict:
        """How the connection is: `connecting`, `connected`, or `refused` with Feishu's reason."""
        if self.refused is not None:
            return {"state": "refused", "detail": " ".join(str(self.refused).split())[:200]}
        connected = self.client is not None and getattr(self.client, "_conn", None) is not None
        return {"state": "connected" if connected else "connecting", "detail": ""}

    @staticmethod
    def _content(cards: dict) -> str:
        return json.dumps(cards, ensure_ascii=False)

    async def send(self, cards: dict, to: str, key: str = "") -> str:
        """Sends a card to one person and returns the id of the message. `key` keeps Feishu from
        taking the same card twice."""
        body = CreateMessageRequestBody.builder().receive_id(to).msg_type("interactive").content(self._content(cards))
        if key:
            body = body.uuid(key[:50])
        request = CreateMessageRequest.builder().receive_id_type("open_id").request_body(body.build()).build()
        reply = await self.api.im.v1.message.acreate(request)
        if not reply.success():
            raise RuntimeError(f"Feishu would not take the card: {reply.code} {reply.msg}")
        return reply.data.message_id

    async def rewrite(self, message: str, cards: dict) -> None:
        """Makes the message show another card."""
        request = PatchMessageRequest.builder().message_id(message).request_body(
            PatchMessageRequestBody.builder().content(self._content(cards)).build()).build()
        reply = await self.api.im.v1.message.apatch(request)
        if not reply.success():
            raise RuntimeError(f"Feishu would not take the new card: {reply.code} {reply.msg}")


class FeishuBot:
    """Answers what is sent to the bot, each question with one card that is rewritten as its answer
    goes on. It has no connection until `configure` names the app to connect as."""

    def __init__(self, answer):
        # `answer(question, history)` answers as the page is answered, on the service's loop.
        self._answer = answer
        self.transport = None
        self._key = None  # the app it is connected as
        self._loop = None
        self.public_url, self.history_turns, self.history_chars = "", 0, 0
        self.detail = ""  # why there is no connection while the configuration asks for one
        self.seen, self.conversations = Seen(), Conversations()
        self.dealt = 0  # messages answered, or found not to be questions
        self._dealing = set()  # the questions being answered

    def configure(self, enabled: bool, app_id: str = "", app_secret: str = "", public_url: str = "",
                  turns: int = 0, chars: int = 0, detail: str = "") -> None:
        """Connects as the app given, or does without a connection; and says where the web pages are
        reached and how much of a chat's earlier questions a follow-up is read with. Called on the
        service's loop."""
        self._loop = asyncio.get_running_loop()
        self.public_url, self.history_turns, self.history_chars = public_url.rstrip("/"), turns, chars
        self.detail = "" if enabled else detail
        key = (app_id, app_secret) if enabled else None
        # The same app is left as it is, unless Feishu would not take it: saving again is then a new try.
        if key == self._key and not (self.transport is not None and self.transport.refused is not None):
            return
        self.stop()
        self._key = key
        if key is not None:
            self.transport = LongConnection(*key)
            self.transport.start(self.receive)

    def stop(self) -> None:
        """Puts the connection away; the next `configure` opens a new one."""
        if self.transport is not None:
            self.transport.stop()
            self.transport = None
        self._key = None
        self.conversations.clear()

    def receive(self, data) -> None:
        """Hands a question over to the service's loop. Called on the connection's own loop, where
        Feishu waits three seconds for each message: nothing may hold it up or fail."""
        try:
            asked = asked_of(data)
            if asked is not None and self._loop is not None:
                asyncio.run_coroutine_threadsafe(self._tracked(asked), self._loop)
        except Exception:
            log.exception("the Feishu bot could not take up a message")

    @property
    def busy(self) -> int:
        """The questions being answered."""
        return len(self._dealing)

    async def _tracked(self, asked: Asked) -> None:
        self._dealing.add(asyncio.current_task())
        try:
            await self._deal(asked)
        finally:
            self._dealing.discard(asyncio.current_task())
            self.dealt += 1

    async def _deal(self, asked: Asked) -> None:
        if not self.seen.take(asked.message) or self.transport is None:
            return
        transport = self.transport
        try:
            # Feishu takes a card with the same key once, so a message sent again costs no second card.
            message = await transport.send(looking(asked.question), asked.asker, key=asked.message)
        except Exception as exc:
            self.seen.give_back(asked.message)  # not answered: Feishu may send it again, and it should be taken then
            log.error("the Feishu bot could not answer: no card was sent for a question: %s", exc)
            return
        try:
            await self._fill(transport, message, asked)
        except LookupError:
            await self._rewrite(transport, message, unbuilt(asked.question), last=True)
        except Unanswered as exc:
            log.warning("the Feishu bot could not answer a question: %s", exc)
            await self._rewrite(transport, message, failed(asked.question, str(exc)), last=True)
        except Exception as exc:
            log.exception("the Feishu bot could not answer a question")
            await self._rewrite(transport, message, failed(asked.question, str(exc)), last=True)

    async def _fill(self, transport, message: str, asked: Asked) -> None:
        """Answers the question and keeps its card up to date with how it goes."""
        question, answer, steps = asked.question, None, 0
        history = self.conversations.history(asked.chat, self.history_turns, self.history_chars)
        async for event in self._answer(question, history):
            if event["type"] == "queued":
                await self._rewrite(transport, message, waiting(question, event["ahead"]))
            elif event["type"] == "step_start":
                steps += 1
            elif event["type"] == "error":  # the answering itself broke off
                raise Unanswered(str(event.get("error") or "回答中途出错了"))
            elif event["type"] == "answer":
                if event["status"] == "failed":
                    raise Unanswered(str(event.get("error") or "模型没有给出回答"))
                answer = event
        if answer is None:
            raise Unanswered("这次没有得到回答")
        self.conversations.remember(asked.chat, question, answer["text"], self.history_turns)
        usage = answer.get("usage") or {}
        await self._rewrite(transport, message, answered(question, answer["text"], answer.get("sources") or [],
                                                          answer.get("pages") or [], self.public_url,
                                                          usage.get("seconds"), steps), last=True)

    @staticmethod
    async def _rewrite(transport, message: str, cards: dict, last: bool = False) -> None:
        """Shows another card on the message. One that cannot be shown along the way is no loss; the
        last one is, since the card would then stay as it was."""
        try:
            await transport.rewrite(message, cards)
        except Exception as exc:
            (log.error if last else log.warning)("the Feishu bot could not update a card: %s", exc)

    def state(self) -> dict:
        """How the bot is, for whoever keeps the service: off, connecting, connected, or why not."""
        if self.transport is None:
            return {"enabled": False, "state": "off", "detail": self.detail}
        return {"enabled": True, **self.transport.state(), "answering": self.busy}
