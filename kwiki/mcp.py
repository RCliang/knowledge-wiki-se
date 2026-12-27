"""The knowledge base as MCP tools, for whatever speaks the Model Context Protocol: the team's own
bot, an agent platform, an assistant. One endpoint, `/mcp`, on the service. A request brings a token:
`mcp_token` lets it ask, read and look, `mcp_operate_token` also starts builds and syncs. Nothing is
pushed to anyone: whoever starts a build looks up how it went.

A question is answered as the page and the Feishu bot are answered, in the same queue. Asking
returns at once with a number to take the answer by: one answer can take minutes, while callers
stop waiting after about a minute.
"""
import asyncio
import contextlib
import contextvars
import hmac
import json
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import httpx
from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from .query import unanswered

log = logging.getLogger(__name__)
# At INFO the SDK logs every request it serves and every tool that refuses, which for a service that
# runs for weeks is noise. Warnings and errors still come through.
logging.getLogger("mcp").setLevel(logging.WARNING)

KEPT = 3600  # seconds a question asked here and its answer are kept, to be taken by get_answer
WAIT_ROOM = 50  # seconds get_answer waits at most: callers give up waiting around a minute
READ, OPERATE = "read", "operate"  # what a token lets its caller do
INSTRUCTIONS = ("这是团队的知识库。回答问题用 ask_question 提问、get_answer 取回答，回答里的出处可以直接转给提问的人；"
                "知识库没有的内容，回答会以「知识库中未收录」或 “Not in the wiki” 开头。要自己查资料，用 search_wiki 找、read_wiki_page 读。"
                "要核对一条规则的团队口径，用 get_rule_context：给出议题 ID 和问题涉及的适用范围，直接拿到有效的裁决、是否适用于该范围、"
                "原文定位和版本快照，不调用模型；applicable_decision 为空时不要套用规则，按 review_reasons 说明缺什么。"
                "构建和同步会改动知识库，只在被明确要求时做。")

_role = contextvars.ContextVar("kwiki_mcp_role", default=None)  # the token the request being served brought


@dataclass(frozen=True)
class Base:
    """What the service lends the tools: what it does for its own pages, the same way and under the
    same locks. A function that cannot do what is asked raises HTTPException, ValueError, LookupError
    or httpx.HTTPError."""

    built: Callable[[], bool]  # whether there is a wiki to be asked
    history: Callable[[list[dict]], list[dict]]  # earlier turns of a conversation, as far as a follow-up is read with them
    ask: Callable  # (question, history): the events of one question, as the page is shown them
    search: Callable  # (query)
    page: Callable  # (path)
    conflicts: Callable
    rule: Callable  # (issue_id, scope): one issue as a rule is asked about, read alone
    revision: Callable  # {"revision": the commit of what is published, "decision_seq": the newest decision's number}
    changes: Callable  # how the documents on hand differ from those behind the wiki
    runs: Callable  # (limit): the most recent runs
    run: Callable  # (run_id): one run with its metrics and report
    building: Callable[[], bool]  # whether a build is going on
    start: Callable  # (mode): starts a build, {"run_id": its id}
    sync: Callable  # (dry_run): syncs the documents from Feishu


class Turn(BaseModel):
    """An earlier question of a conversation and its answer, for a follow-up to be read in context."""
    question: str = Field(min_length=1, max_length=50000)
    answer: str = Field(max_length=200000)


@dataclass
class Ticket:
    """A question asked here: how far its answer is, and the answer once there is one."""
    id: str
    question: str
    state: str = "queued"  # queued, answering, done or failed
    ahead: int = 0  # the questions still to be answered first
    steps: int = 0
    answer: str = ""
    sources: list = field(default_factory=list)
    pages: list = field(default_factory=list)
    seconds: float | None = None
    error: str = ""
    asked_at: float = 0.0
    settled_at: float = 0.0  # when it came out done or failed
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    # What the answer was said from, as its event carried it: the snapshot of knowledge and decisions,
    # the issues on the pages the answer names, and the versions beside them. Kept as it came, so
    # taking the answer again tells the same, whatever was decided since.
    basis: dict = field(default_factory=dict)
    source_details: list = field(default_factory=list)  # where the evidence of those issues is written


def located(event: dict) -> list:
    """The located evidence of the issues an answer names, one entry per passage, apart from
    `sources`, which stays the short list of documents it always was."""
    seen, details = set(), []
    for issue in [*(event.get("conflicts") or []), *(event.get("decisions") or [])]:
        for source in issue.get("sources") or []:
            place = (source.get("doc_slug"), source.get("source_line"), source.get("quote"))
            if place[1:] == (None, None) or place in seen:
                continue
            seen.add(place)
            details.append({key: source[key] for key in ("doc_slug", "title", "source_line", "quote", "approximate")
                            if key in source})
    return details


def told(ticket: Ticket) -> dict:
    """A question as its caller is told of it."""
    out = {"question_id": ticket.id, "question": ticket.question, "state": ticket.state}
    if ticket.state == "queued":
        out["ahead"] = ticket.ahead
    if ticket.state == "answering":
        out["steps"] = ticket.steps
    if ticket.state == "done":
        out.update(answer=ticket.answer, unanswered=unanswered(ticket.answer), sources=ticket.sources,
                   pages=ticket.pages, steps=ticket.steps, seconds=ticket.seconds,
                   source_details=ticket.source_details, **ticket.basis)
    return out


class Questions:
    """The questions asked over MCP and how far each is answered. In memory for an hour, gone when
    the service restarts."""

    def __init__(self, answer, kept: float = KEPT, clock=time.monotonic):
        self._answer = answer  # `answer(question, history)`, on the service's loop
        self._kept, self._clock = kept, clock
        self._tickets: OrderedDict[str, Ticket] = OrderedDict()
        self._tasks: set[asyncio.Task] = set()  # the questions being answered

    def ask(self, question: str, history: list[dict]) -> Ticket:
        """Takes up a question and returns its ticket at once; the answer goes into it."""
        ticket = Ticket(uuid.uuid4().hex, question, asked_at=self._clock())
        self._tickets[ticket.id] = ticket
        task = asyncio.create_task(self._fill(ticket, history))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        self._forget()
        return ticket

    async def get(self, ticket_id: str, wait: float = 0) -> dict:
        """How the question stands, once it has settled or `wait` seconds have passed. A question
        that failed raises LookupError with why, as does a number nothing is kept for."""
        self._forget()
        ticket = self._tickets.get(ticket_id)
        if ticket is None:
            raise LookupError("没有这个问题：回答只保留一小时，请重新提问")
        if wait > 0 and not ticket.settled.is_set():
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(ticket.settled.wait(), wait)
        if ticket.state == "failed":
            raise LookupError(ticket.error)
        return told(ticket)

    async def close(self) -> None:
        """Ends the questions being answered: the service is stopping."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _fill(self, ticket: Ticket, history: list[dict]) -> None:
        """Answers the question as the page is answered, keeping the ticket up to date."""
        answered = False
        try:
            async for event in self._answer(ticket.question, history):
                kind = event["type"]
                if kind == "queued":
                    ticket.ahead = event["ahead"]
                elif kind == "step_start":
                    ticket.state, ticket.ahead = "answering", 0
                    ticket.steps += 1
                elif kind == "error":  # the answering itself broke off
                    raise RuntimeError(str(event.get("error") or "回答中途出错了"))
                elif kind == "answer":
                    if event["status"] == "failed":
                        raise RuntimeError(str(event.get("error") or "模型没有给出回答"))
                    answered = True
                    ticket.answer = event["text"]
                    ticket.sources = [{key: source[key] for key in ("doc_slug", "title", "url")}
                                      for source in event.get("sources") or []]
                    ticket.pages = list(event.get("pages") or [])
                    ticket.seconds = (event.get("usage") or {}).get("seconds")
                    # Taken from the event as it came: no later reading of what is decided now.
                    ticket.basis = {key: event[key] for key in
                                    ("snapshot", "conflicts", "decisions", "knowledge_revision", "build_run_id",
                                     "decision_version", "verification_status") if key in event}
                    ticket.source_details = located(event)
            if not answered:
                raise RuntimeError("这次没有得到回答")
            ticket.state = "done"
        except asyncio.CancelledError:
            ticket.state, ticket.error = "failed", "服务正在停止，回答中断了"
            raise
        except Exception as exc:
            log.warning("a question asked over MCP got no answer: %s", exc)
            ticket.state, ticket.error = "failed", str(exc)
        finally:
            ticket.settled_at = self._clock()
            ticket.settled.set()
            self._forget()

    def _forget(self) -> None:
        """Lets go of the questions settled longer ago than the service keeps them."""
        for key, ticket in list(self._tickets.items()):
            if ticket.settled.is_set() and self._clock() - max(ticket.asked_at, ticket.settled_at) > self._kept:
                del self._tickets[key]


def _took(fn, *args, **kwargs):
    """What a function of the service returns, with its refusals as the error a tool reports."""
    try:
        return fn(*args, **kwargs)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc
    except (ValueError, LookupError, httpx.HTTPError) as exc:
        raise ToolError(str(exc)) from exc


async def _done(fn, *args, **kwargs):
    """The same for a function that has to be waited for."""
    try:
        return await fn(*args, **kwargs)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc
    except (ValueError, LookupError, httpx.HTTPError) as exc:
        raise ToolError(str(exc)) from exc


def _operate() -> None:
    """Lets only a request with the token that may change the knowledge base go on."""
    if _role.get() != OPERATE:
        log.warning("a request bringing the reading token asked for a tool that changes the knowledge base")
        raise ToolError("这个令牌只能提问、阅读和查看。发起构建和同步要用 mcp_operate_token 那个令牌。")


def _brief(detail: dict) -> dict:
    """A run as a caller needs it: how it stands, how far each stage got, and what failed, without
    the accounting of every task."""
    tasks = (detail.get("metrics") or {}).get("tasks") or []
    stages: dict[str, dict[str, int]] = {}
    for task in tasks:
        stage = stages.setdefault(task.get("stage") or "?", {"tasks": 0, "done": 0, "failed": 0})
        stage["tasks"] += 1
        if task.get("status") in ("done", "failed"):
            stage[task["status"]] += 1
    failed = [{"stage": task.get("stage"), "task": task.get("task"), "error": task.get("error")}
              for task in tasks if task.get("status") == "failed"]
    kept = ("run_id", "status", "mode", "label", "error", "commit", "pruned", "created_at", "started_at",
            "finished_at", "changes")
    return {**{key: detail[key] for key in kept if detail.get(key) is not None}, "stages": stages,
            "failed_tasks": failed[:10], "report": detail.get("report")}


def _sdk_server(**options) -> MCPServer:
    """The SDK's server, in a service that logs as it pleases. The SDK's constructor also sets the root
    logger up for a program of its own; what it added is taken back out."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    try:
        return MCPServer(**options)
    finally:
        for handler in [handler for handler in root.handlers if handler not in handlers]:
            root.removeHandler(handler)
        root.setLevel(level)


def tool_server(base: Base, questions: Questions) -> MCPServer:
    """The tools, over what the service already does. Asking a question and taking its answer are two
    calls: one answer can run for minutes, and callers stop waiting after about a minute."""
    server = _sdk_server(name="kwiki", instructions=INSTRUCTIONS)
    Question = Annotated[str, Field(min_length=1, max_length=50000)]  # as long as the page lets a question be
    Name = Annotated[str, Field(min_length=1, max_length=200)]

    @server.tool(description="向知识库提一个问题，立刻返回问询号（question_id），回答要用 get_answer 来取，通常要几十秒到几分钟。"
                             "回答带出处；知识库里口径不一的地方会两边都列出来；知识库里没有的内容，回答以「知识库中未收录」或 “Not in the wiki” 开头。"
                             "追问时把此前几轮的问答放进 history。")
    async def ask_question(question: Question, history: list[Turn] | None = None) -> dict[str, Any]:
        if not base.built():
            raise ToolError("知识库还没有构建，现在回答不了。请维护知识库的人先在网页里构建一次。")
        question = question.strip()
        if not question:
            raise ToolError("question 不能是空的")
        turns = base.history([turn.model_dump() for turn in history or []])
        return told(questions.ask(question, turns))

    @server.tool(description=f"取一个问题的回答，question_id 来自 ask_question。回答还没好时最多等 wait_seconds 秒（最多 {WAIT_ROOM}），"
                             "仍未答完就返回当前状态：queued 是排队中（ahead 是前面还有几个问题），answering 是正在查，"
                             f"稍后再取一次。回答保留 {KEPT // 60} 分钟。")
    async def get_answer(question_id: Name, wait_seconds: float = WAIT_ROOM) -> dict[str, Any]:
        try:
            return await questions.get(question_id.strip(), min(max(wait_seconds, 0), WAIT_ROOM))
        except LookupError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(description="在知识库里按关键词找：给出的每个关键词都要出现在同一行才算命中。返回命中的页面和行，"
                             "适合先定位、再用 read_wiki_page 读整页。rule_refs 列出其中是某条规则（冲突议题）所在行的命中及其议题 ID，"
                             "snapshot 是这次读取的版本；只按名称命中的页面没有行，要读页才知道它有哪些规则。")
    def search_wiki(query: Annotated[str, Field(min_length=1, max_length=500)]) -> dict[str, Any]:
        return _took(base.search, query.strip())

    @server.tool(description="读知识库的一页：正文（Markdown）、它引用的文档、其中的口径冲突、链入和链出的页面。"
                             "path 来自 search_wiki 的 pages 或 get_answer 的 pages。issues 是这一页上的规则议题，"
                             "各带当前有效的裁决（current_decision，含结论、范围、理由、裁决人、时间）、是否仍有效（active）、"
                             "证据状态和待复核原因（review_reasons）；页面没有提问范围，所以 applicable_decision 不在这里判断。")
    def read_wiki_page(path: Name) -> dict[str, Any]:
        return _took(base.page, path.strip())

    @server.tool(description="列出知识库冲突和风险。issues 为去重议题，含出处、处理状态和裁决历史，"
                             "conflict_delta 是发布变化，count/items 为原始引用行。每个议题带当前有效的裁决（current_decision）"
                             "和它是否仍有效；仅采纳 active 且 current_decision 非空的结论，stale 的议题要复核证据。")
    def list_conflicts() -> dict[str, Any]:
        return _took(base.conflicts)

    @server.tool(description="查一条规则的团队口径，不调用模型、不写入任何东西。issue_id 来自 search_wiki 的 rule_refs、"
                             "read_wiki_page 的 issues 或 list_conflicts；scope 是本次问题涉及的适用范围（如某类订单），可省略。"
                             "一次返回：议题原文、当前有效的裁决 current_decision（结论、范围、理由、裁决人、时间）、"
                             "对所问范围是否适用（scope_match 与 applicable_decision）、待复核原因 review_reasons、"
                             "原文来源及定位（source_line 是原始资料行，approximate 表示估算定位）和版本 snapshot。"
                             "applicable_decision 为 null 时不要套用规则，按 review_reasons 说明所缺依据；"
                             "团队裁决不代表生产部署或实时运行状态。")
    def get_rule_context(issue_id: Annotated[str, Field(min_length=1, max_length=200)], scope: str = "") -> dict[str, Any]:
        return _took(base.rule, issue_id.strip(), scope)

    @server.tool(description="知识库的现状：有没有构建、当前版本（revision 与最新裁决序号 decision_seq）、语料里有哪些文档的变动还没进入知识库、"
                             "最近一次构建的结果、此刻是否正在构建。发起构建之后可以用它看构建结束了没有。")
    def get_wiki_status() -> dict[str, Any]:
        built = base.built()
        changes = _took(base.changes)
        titles = changes.get("titles") or {}
        standing = _took(base.revision) if built else {}
        return {"built": built, "revision": standing.get("revision"), "decision_seq": standing.get("decision_seq"),
                "changes": {group: [titles.get(slug, slug) for slug in changes.get(group, [])]
                            for group in ("added", "modified", "deleted")},
                "building": base.building(), "run": next(iter(_took(base.runs, 1)), None)}

    @server.tool(description="最近的构建记录，新的在前，至多 limit 条。")
    def list_runs(limit: int = 20) -> dict[str, Any]:
        return {"runs": _took(base.runs, min(max(limit, 1), 100))}

    @server.tool(description="一次构建的详情：状态、每个阶段完成了多少、失败的任务和原因、报告。run_id 来自 start_build、"
                             "list_runs 或 get_wiki_status。")
    def get_run(run_id: Name) -> dict[str, Any]:
        return _brief(_took(base.run, run_id.strip()))

    @server.tool(description="发起一次构建，在后台运行，立刻返回 run_id；用 get_run 看进度和结果。mode 为 incremental 时只处理"
                             "语料的变动；full 是全量重建，很费时间，必须同时传 confirm_full=true。")
    async def start_build(mode: Literal["incremental", "full"] = "incremental",
                          confirm_full: bool = False) -> dict[str, Any]:
        _operate()
        if mode == "full" and not confirm_full:
            raise ToolError("全量重建会把整个知识库重新生成一遍，很费时间。确认要做，请再传 confirm_full=true。")
        return await _done(base.start, mode)

    @server.tool(description="从飞书同步文档。dry_run 为 true（默认）只预览会新增、修改、删除哪些文档；为 false 才真的同步，"
                             "并接着发起一次增量构建，返回它的 run_id。")
    async def sync_feishu(dry_run: bool = True) -> dict[str, Any]:
        _operate()
        return await _done(base.sync, dry_run)

    return server


def bearer(scope: Scope) -> bytes | None:
    """The token of the request's `Authorization: Bearer …` header, or None when it carries none."""
    for name, value in scope.get("headers", ()):
        if name == b"authorization":
            scheme, _, token = value.strip().partition(b" ")
            return token.strip() if scheme.lower() == b"bearer" else None
    return None


def held(given: bytes, read: str, operate: str) -> str | None:
    """Which of the tokens a request brings: the right that goes with it, or None for neither."""
    if operate and hmac.compare_digest(given, operate.encode()):
        return OPERATE
    if read and hmac.compare_digest(given, read.encode()):
        return READ
    return None


class Endpoint:
    """/mcp on the service: the SDK's app behind a gate that lets a request through only when it
    brings one of the tokens, and that tells the tools which one it was."""

    def __init__(self, base: Base, tokens: Callable[[], tuple[str, str]]):
        self.questions = Questions(base.ask)
        self._tokens = tokens  # (mcp_token, mcp_operate_token) as configured now
        self.server = tool_server(base, self.questions)
        # Stateless and plain JSON: each request stands on its own, so a caller needs no session, and
        # a bot reads the answer without parsing a stream. The Host header is not checked (the SDK
        # would admit localhost alone): the service is reached under whatever name a team gives it.
        # That check is for a server a browser could reach by where it runs; this one takes a token,
        # which no page in a browser has.
        self.app = self.server.streamable_http_app(
            streamable_http_path="/mcp", json_response=True, stateless_http=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    def route(self) -> Route:
        """The endpoint as a route of the service. It goes before the routes that take every path."""
        return Route("/mcp", self, methods=["GET", "POST", "DELETE"])

    def open(self):
        """To enter for as long as the service runs: it starts the SDK's session manager."""
        return self.app.router.lifespan_context(self.app)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            read, operate = self._tokens()
        except Exception as exc:
            log.error("the configuration cannot be read, so /mcp is not served: %s", exc)
            await self._refuse(scope, receive, send, 503, "the configuration cannot be read, so MCP is not served")
            return
        if not (read or operate):
            await self._refuse(scope, receive, send, 404, "MCP is off: set mcp_token in the configuration")
            return
        given = bearer(scope)
        if given is None:
            await self._refuse(scope, receive, send, 401, "send the token as `Authorization: Bearer <token>`",
                               'Bearer realm="kwiki"')
            return
        role = held(given, read, operate)
        if role is None:
            await self._refuse(scope, receive, send, 401, "unknown token", 'Bearer realm="kwiki", error="invalid_token"')
            return
        if scope["method"] == "GET":
            # The stream a client may open here carries what the server sends on its own, and stateless
            # there is none: it would stay open and empty until the client went. Said so, the client
            # does not open another.
            await Response(status_code=405, headers={"Allow": "POST, DELETE"})(scope, receive, send)
            return
        context = _role.set(role)
        try:
            await self.app(scope, receive, send)
        finally:
            _role.reset(context)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, status: int, said: str,
                      authenticate: str = "") -> None:
        """Answers as the service's other endpoints do when they refuse: `detail` says why."""
        headers = {"WWW-Authenticate": authenticate} if authenticate else {}
        await Response(json.dumps({"detail": said}), status_code=status, media_type="application/json",
                       headers=headers)(scope, receive, send)
