"""Generic OpenAI-compatible tool-use loop (replaces a Managed Agents session thread).

One AgentRunner.run() call = one agent working one task to completion against a Sandbox.
Guards for self-hosted models:
  * max_steps, then one forced tool-less wrap-up turn;
  * repeat detection: the same (tool, args) N times in a row is refused with a nudge;
  * malformed tool-call JSON is reported back to the model (up to max_json_errors in a row);
  * <think>...</think> stripped from content; Hermes-style <tool_call> blocks left in content by a
    server without a tool parser are recovered;
  * long tool results truncated; oldest tool results elided once the context passes a budget.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import ModelConfig, RunnerLimits
from .metrics import Usage
from .tools import Sandbox, ToolError, args_key

THINK = re.compile(r"<think>.*?</think>\s*", re.S)
INLINE_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)
ELIDED = "[已折叠较早的工具返回以节省上下文；如仍需内容请重新调用工具]"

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

    async def run(self, system: str, task: str, sandbox: Sandbox, name: str = "agent") -> AgentResult:
        lim = self.limits
        messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        tools = sandbox.tool_specs()
        usage = Usage()
        t0 = time.monotonic()
        last_key, repeats, json_errors = None, 0, 0
        status, text, error = "max_steps", "", None
        steps = 0
        try:
            for steps in range(1, lim.max_steps + 1):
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
                for call in calls:
                    fn = call["function"]
                    usage.tool_calls += 1
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                        if not isinstance(args, dict):
                            raise ValueError("arguments must be a JSON object")
                    except (json.JSONDecodeError, ValueError) as exc:
                        json_errors += 1
                        usage.tool_errors += 1
                        if json_errors > lim.max_json_errors:
                            raise AgentFailure(f"tool arguments unparseable {json_errors} times in a row: {exc}")
                        result = f"ERROR: 工具 {fn.get('name')} 的参数不是合法 JSON（{exc}）。请修正为合法 JSON 对象后重新调用。"
                    else:
                        json_errors = 0
                        key = args_key(fn.get("name", ""), args)
                        repeats = repeats + 1 if key == last_key else 1
                        last_key = key
                        if repeats >= lim.repeat_threshold:
                            usage.tool_errors += 1
                            result = (
                                f"ERROR: 你已连续 {repeats} 次以完全相同的参数调用 {fn.get('name')}，返回结果不会变化。"
                                "请直接使用已有信息、更换参数，或直接结束任务。"
                            )
                        else:
                            result = self._execute(sandbox, fn.get("name", ""), args, usage)
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": _truncate(result, lim.tool_result_max_chars)})
            else:
                messages.append({"role": "user", "content": WRAP_UP})
                msg = await self._complete(messages, None, usage)
                text = THINK.sub("", msg.content or "").strip()
                messages.append({"role": "assistant", "content": text})
        except AgentFailure as exc:
            status, error = "failed", str(exc)
        except Exception as exc:  # transport errors, server 5xx, timeouts ...
            status, error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            usage.seconds += time.monotonic() - t0
            self._save_transcript(name, messages, status, error)
        return AgentResult(status, text, extract_json_object(text), usage, steps, sorted(sandbox.written), error)

    # --- internals -------------------------------------------------------------------------------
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
        with path.open("w", encoding="utf-8") as f:
            f.write(json.dumps({"status": status, "error": error, "model": self.model.model}, ensure_ascii=False) + "\n")
            for m in messages:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")


# --- helpers ---------------------------------------------------------------------------------------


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
