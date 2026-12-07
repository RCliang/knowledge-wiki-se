"""Generic OpenAI-compatible tool-use loop (replaces a Managed Agents session thread).

One AgentRunner.run() call = one agent working one task to completion against a Sandbox.
Guards for self-hosted models:
  * max_steps, then one forced tool-less wrap-up turn;
  * repeat detection: the same (tool, args) N times in a row is refused; one more identical call ends the task;
  * write_file to the same path is capped, and a long streak of list_dir/grep_search with no read or write ends the task;
  * malformed tool-call JSON is reported back to the model (up to max_json_errors in a row);
  * <think>...</think> stripped from content; Hermes-style <tool_call> blocks left in content by a
    server without a tool parser are recovered;
  * long tool results truncated; oldest tool results elided once the context passes a budget.
"""

from __future__ import annotations

import inspect
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import ModelConfig, RunnerLimits
from .metrics import Usage
from .storage import write_text
from .tools import Sandbox, ToolError, args_key

THINK = re.compile(r"<think>.*?</think>\s*", re.S)
INLINE_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)
ELIDED = "[已折叠较早的工具返回以节省上下文；如仍需内容请重新调用工具]"
SEARCH_TOOLS = {"list_dir", "grep_search"}
MAX_WRITES_PER_PATH = 2  # create plus one correction; further overwrites are idle rewrites
EventHook = Callable[[dict], Awaitable[None] | None]


async def emit(hook: EventHook | None, event: dict) -> None:
    if hook is not None:
        pending = hook(event)
        if inspect.isawaitable(pending):
            await pending

WRAP_UP = (
    "你已达到本任务的工具调用步数上限。请不要再调用任何工具，"
    "立即严格按照系统指令要求的格式返回最终结果。"
)


@dataclass
class AgentResult:
    status: str  # ok | max_steps | failed
    text: str
    data: dict | None
    usage: Usage
    steps: int
    written: list[str] = field(default_factory=list)
    error: str | None = None


class AgentFailure(Exception):
    pass


class AgentRunner:
    def __init__(self, client: Any, model: ModelConfig, limits: RunnerLimits, transcript_dir: Path | None = None):
        self.client = client
        self.model = model
        self.limits = limits
        self.transcript_dir = Path(transcript_dir) if transcript_dir else None

    async def run(self, system: str, task: str, sandbox: Sandbox, name: str = "agent",
                  on_event: EventHook | None = None) -> AgentResult:
        lim = self.limits
        messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        tools = sandbox.tool_specs()
        usage = Usage()
        t0 = time.monotonic()
        last_key, repeats, json_errors = None, 0, 0
        write_counts: dict[str, int] = {}
        search_streak = 0
        status, text, error = "max_steps", "", None
        steps = 0
        try:
            for steps in range(1, lim.max_steps + 1):
                await emit(on_event, {"type": "step_start", "step": steps, "max_steps": lim.max_steps})
                self._elide(messages)
                msg = await self._complete(messages, tools, usage)
                content = THINK.sub("", msg.content or "").strip()
                calls = _tool_calls_of(msg)
                if not calls:
                    calls, content = _inline_calls(content, steps)
                if not calls:
                    status, text = "ok", content
                    messages.append({"role": "assistant", "content": content})
                    break
                messages.append({"role": "assistant", "content": content or None, "tool_calls": calls})
                force_wrap = False
                for call in calls:
                    fn = call["function"]
                    tool = fn.get("name", "")
                    errors_before = usage.tool_errors
                    usage.tool_calls += 1
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                        if not isinstance(args, dict):
                            raise ValueError("arguments must be a JSON object")
                    except (json.JSONDecodeError, ValueError) as exc:
                        await emit(on_event, {"type": "tool_call", "step": steps, "tool": tool, "args": None})
                        json_errors += 1
                        usage.tool_errors += 1
                        if json_errors > lim.max_json_errors:
                            raise AgentFailure(f"tool arguments unparseable {json_errors} times in a row: {exc}")
                        result = f"ERROR: 工具 {fn.get('name')} 的参数不是合法 JSON（{exc}）。请修正为合法 JSON 对象后重新调用。"
                    else:
                        json_errors = 0
                        await emit(on_event, {"type": "tool_call", "step": steps, "tool": tool, "args": args})
                        key = args_key(tool, args)
                        repeats = repeats + 1 if key == last_key else 1
                        last_key = key
                        path = str(args.get("path") or "").strip().replace("\\", "/")
                        if tool == "write_file" and path:
                            write_counts[path] = write_counts.get(path, 0) + 1
                        if tool in SEARCH_TOOLS:
                            search_streak += 1
                        else:
                            search_streak = 0
                        refusal = _idle_refusal(
                            tool, path, repeats, write_counts.get(path, 0), search_streak, lim.repeat_threshold
                        )
                        if refusal is not None:
                            usage.tool_errors += 1
                            result, force_wrap = refusal
                        else:
                            result = self._execute(sandbox, tool, args, usage)
                    await emit(on_event, {"type": "tool_result", "step": steps, "tool": tool,
                                          "ok": usage.tool_errors == errors_before, "preview": result[:512]})
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": _truncate(result, lim.tool_result_max_chars)})
                    if force_wrap:
                        break
                if force_wrap:
                    text = await self._wrap_up(messages, usage)
                    break
            else:
                text = await self._wrap_up(messages, usage)
        except AgentFailure as exc:
            status, error = "failed", str(exc)
        except Exception as exc:  # transport errors, server 5xx, timeouts ...
            status, error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            usage.seconds += time.monotonic() - t0
            self._save_transcript(name, messages, status, error)
        await emit(on_event, {"type": "answer", "status": status, "text": text, "error": error, "usage": asdict(usage)})
        return AgentResult(status, text, extract_json_object(text), usage, steps, sorted(sandbox.written), error)

    # --- internals -------------------------------------------------------------------------------
    async def _wrap_up(self, messages: list[dict], usage: Usage) -> str:
        messages.append({"role": "user", "content": WRAP_UP})
        msg = await self._complete(messages, None, usage)
        text = THINK.sub("", msg.content or "").strip()
        messages.append({"role": "assistant", "content": text})
        return text

    async def _complete(self, messages: list[dict], tools: list[dict] | None, usage: Usage):
        m = self.model
        kwargs: dict[str, Any] = dict(
            model=m.model, messages=messages, temperature=m.temperature, max_tokens=m.max_tokens, timeout=m.timeout_s
        )
        if tools:
            kwargs.update(tools=tools, tool_choice="auto")
        if m.extra_body:
            kwargs["extra_body"] = m.extra_body
        resp = await self.client.chat.completions.create(**kwargs)
        usage.add_completion(getattr(resp, "usage", None))
        if not resp.choices:
            raise AgentFailure("model returned no choices")
        return resp.choices[0].message

    @staticmethod
    def _execute(sandbox: Sandbox, name: str, args: dict, usage: Usage) -> str:
        try:
            return sandbox.dispatch(name, args)
        except ToolError as exc:
            usage.tool_errors += 1
            return f"ERROR: {exc}"
        except Exception as exc:  # never let one tool bug kill the whole batch
            usage.tool_errors += 1
            return f"ERROR: internal tool failure ({type(exc).__name__}: {exc})"

    def _elide(self, messages: list[dict]) -> None:
        lim = self.limits
        total = sum(len(str(m.get("content") or "")) for m in messages)
        if total <= lim.context_budget_chars:
            return
        tool_idx = [i for i, m in enumerate(messages) if m["role"] == "tool" and m["content"] != ELIDED]
        for i in tool_idx[: max(0, len(tool_idx) - lim.keep_recent_tool_results)]:
            total -= len(messages[i]["content"]) - len(ELIDED)
            messages[i]["content"] = ELIDED
            if total <= lim.context_budget_chars:
                break

    def _save_transcript(self, name: str, messages: list[dict], status: str, error: str | None) -> None:
        if not self.transcript_dir:
            return
        self.transcript_dir.mkdir(parents=True, exist_ok=True)
        path = self.transcript_dir / f"{name}.jsonl"
        header = {"status": status, "error": error, "model": self.model.model}
        write_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in [header, *messages]))


# --- helpers ---------------------------------------------------------------------------------------


def _idle_refusal(
    name: str, path: str, repeats: int, writes: int, search_streak: int, repeat_threshold: int
) -> tuple[str, bool] | None:
    """Refuse a call that continues a spin. The bool asks the runner to wrap the task up now.

    The first refusal is a nudge the model can obey. The same spin one step later ends the task,
    instead of burning the rest of max_steps.
    """
    search_limit = repeat_threshold * 2
    if repeats >= repeat_threshold:
        return (
            f"ERROR: 你已连续 {repeats} 次以完全相同的参数调用 {name}，返回结果不会变化。"
            "请直接使用已有信息、更换参数，或直接结束任务。",
            repeats > repeat_threshold,
        )
    if name == "write_file" and path and writes > MAX_WRITES_PER_PATH:
        return (
            f"ERROR: 你已用 write_file 覆盖 {path} {writes - 1} 次。停止重写该文件；"
            "需要修改请用 patch_file，否则去处理其他文件，或直接结束任务。",
            writes > MAX_WRITES_PER_PATH + 1,
        )
    if name in SEARCH_TOOLS and search_streak >= search_limit:
        return (
            "ERROR: 你已连续多次 list_dir / grep_search 而没有阅读或写入。"
            "请改为 read_file 读具体文件，或 write_file 写入页面。路径不存在就不要再搜它，docs/ 下没有批次子目录。",
            search_streak > search_limit,
        )
    return None


def _tool_calls_of(msg) -> list[dict]:
    out = []
    for i, tc in enumerate(getattr(msg, "tool_calls", None) or []):
        fn = tc.function if hasattr(tc, "function") else tc["function"]
        name = fn.name if hasattr(fn, "name") else fn["name"]
        arguments = fn.arguments if hasattr(fn, "arguments") else fn.get("arguments")
        tc_id = (tc.id if hasattr(tc, "id") else tc.get("id")) or f"call-{i}"
        out.append({"id": tc_id, "type": "function", "function": {"name": name, "arguments": arguments or "{}"}})
    return out


def _inline_calls(content: str, step: int) -> tuple[list[dict], str]:
    """Recover Hermes/Qwen-style <tool_call>{"name":..,"arguments":{..}}</tool_call> left in content."""
    calls = []
    for i, m in enumerate(INLINE_CALL.finditer(content)):
        try:
            obj = json.loads(m.group(1))
            args = obj.get("arguments", {})
            calls.append({
                "id": f"inline-{step}-{i}",
                "type": "function",
                "function": {"name": obj["name"], "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)},
            })
        except (json.JSONDecodeError, KeyError, AttributeError):
            continue
    if calls:
        content = INLINE_CALL.sub("", content).strip()
    return calls, content


def _truncate(text: str, limit: int) -> str:
    text = str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[truncated {len(text) - limit} characters; read a narrower range]"


def extract_json_object(text: str) -> dict | None:
    """The agent's final JSON result: a fenced ```json block, else the outermost {...} that parses."""
    if not text:
        return None
    for m in FENCE.finditer(text):
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    while start != -1:
        end = text.rfind("}")
        while end > start:
            try:
                obj = json.loads(text[start : end + 1])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
            end = text.rfind("}", start, end)
        start = text.find("{", start + 1)
    return None
