"""Tests for kwiki.runner guards (repeat detection, JSON error recovery, max_steps, inline tool_call)."""

import asyncio
import json
from types import SimpleNamespace

from kwiki.config import ModelConfig, RunnerLimits
from kwiki.runner import AgentRunner
from kwiki.tools import Mount, Sandbox


def _resp(content: str = "", tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, prompt_tokens_details=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=usage)


def _tc(name: str, arguments: str, tc_id: str = "c1"):
    return SimpleNamespace(id=tc_id, function=SimpleNamespace(name=name, arguments=arguments))


class FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls += 1
        return self._responses.pop(0)


def test_repeat_detection_and_json_error_recovery(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.txt").write_text("hello\n", encoding="utf-8")
    sb = Sandbox.of(Mount("docs", docs, writable=False))

    client = FakeClient([
        _resp(tool_calls=[_tc("read_file", "{bad json", "c0")]),
        _resp(tool_calls=[_tc("read_file", json.dumps({"path": "docs/a.txt"}), "c1")]),
        _resp(tool_calls=[_tc("read_file", json.dumps({"path": "docs/a.txt"}), "c2")]),
        _resp(tool_calls=[_tc("read_file", json.dumps({"path": "docs/a.txt"}), "c3")]),
        _resp(content="<think>done</think>\n```json\n{\"ok\": true}\n```"),
    ])
    runner = AgentRunner(client, ModelConfig(), RunnerLimits(max_steps=10, repeat_threshold=3, max_json_errors=2))
    res = asyncio.run(runner.run("sys", "task", sb, name="t1"))
    assert res.status == "ok"
    assert res.data == {"ok": True}
    assert res.usage.tool_errors == 2  # 1 bad json + 1 repeat refusal


def test_inline_tool_call_and_max_steps_wrapup(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.txt").write_text("hello\n", encoding="utf-8")
    sb = Sandbox.of(Mount("docs", docs, writable=False))

    client = FakeClient([
        _resp(content='<tool_call>{"name": "list_dir", "arguments": {"path": "docs"}}</tool_call>'),
        _resp(content='<tool_call>{"name": "read_file", "arguments": {"path": "docs/a.txt"}}</tool_call>'),
        _resp(content='{"wrapped": true}'),
    ])
    runner = AgentRunner(client, ModelConfig(), RunnerLimits(max_steps=2))
    res = asyncio.run(runner.run("sys", "task", sb, name="t2"))
    assert res.status == "max_steps"
    assert res.data == {"wrapped": True}
    assert res.usage.tool_calls == 2
