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


def test_same_path_rewrites_and_search_streak_stop_early(tmp_path):
    docs, wiki = tmp_path / "docs", tmp_path / "wiki"
    docs.mkdir()
    (docs / "a.txt").write_text("hello\n", encoding="utf-8")
    wiki.mkdir()
    sb = Sandbox.of(
        Mount("docs", docs, writable=False),
        Mount("wiki", wiki, writable=True, validate_markdown=True),
    )

    def page(n: int) -> str:
        return f"---\nname: acme\ndescription: test page\n---\n## Overview\n- Fact {n}\n"

    client = FakeClient([
        _resp(tool_calls=[_tc("write_file", json.dumps({"path": "wiki/acme.md", "content": page(1)}), "w1")]),
        _resp(tool_calls=[_tc("write_file", json.dumps({"path": "wiki/acme.md", "content": page(2)}), "w2")]),
        _resp(tool_calls=[_tc("write_file", json.dumps({"path": "wiki/acme.md", "content": page(3)}), "w3")]),
        _resp(tool_calls=[_tc("write_file", json.dumps({"path": "wiki/acme.md", "content": page(4)}), "w4")]),
        _resp(content='{"stopped": true}'),
    ])
    runner = AgentRunner(client, ModelConfig(), RunnerLimits(max_steps=20, repeat_threshold=3))
    res = asyncio.run(runner.run("sys", "task", sb, name="writes"))
    assert res.status == "max_steps" and res.stop_reason == "idle"  # a guard ended the spin, not the budget
    assert res.data == {"stopped": True}
    assert client.calls == 5  # 2 writes, 2 refusals, 1 wrap-up — not the remaining step budget
    text = (wiki / "acme.md").read_text(encoding="utf-8")
    assert "Fact 2" in text and "Fact 3" not in text

    searches = [
        _resp(tool_calls=[_tc("list_dir", json.dumps({"path": path}), f"s{i}")])
        for i, path in enumerate(["docs", "wiki", "wiki/a", "wiki/b", "wiki/c", "wiki/d", "wiki/e"])
    ]
    client = FakeClient(searches + [_resp(content='{"stopped": true}')])
    runner = AgentRunner(client, ModelConfig(), RunnerLimits(max_steps=20, repeat_threshold=3))
    res = asyncio.run(runner.run("sys", "task", sb, name="searches"))
    assert res.status == "max_steps" and res.stop_reason == "idle"
    assert client.calls == 8  # 5 searches, 2 refusals, 1 wrap-up


def test_inverse_patches_count_as_a_loop_but_distinct_edits_are_allowed(tmp_path):
    page = tmp_path / "note.md"
    page.write_text("start\nsecond line")
    sb = Sandbox.of(Mount("wiki", tmp_path, writable=True))
    edits = [("start", "a"), ("a", "b"), ("b", "a"), ("a", "b"), ("b", "a")]
    calls = [_resp(tool_calls=[_tc("patch_file", json.dumps(
        {"path": "wiki/note.md", "old_str": old, "new_str": new}
    ), f"p{i}")]) for i, (old, new) in enumerate(edits)]
    # Interleaving work on another page must not hide the undo cycle.
    (tmp_path / "other.md").write_text("a")
    calls.insert(3, _resp(tool_calls=[_tc("patch_file", json.dumps(
        {"path": "wiki/other.md", "old_str": "a", "new_str": "b"}
    ), "other")]))
    calls.insert(4, _resp(tool_calls=[_tc("patch_file", json.dumps(
        {"path": "wiki/note.md", "old_str": "second line", "new_str": "different line"}
    ), "other-passage")]))
    client = FakeClient(calls + [_resp(content='{"stopped": true}')])
    runner = AgentRunner(client, ModelConfig(), RunnerLimits(max_steps=20, repeat_threshold=3))
    res = asyncio.run(runner.run("sys", "task", sb, name="undo"))
    assert res.stop_reason == "idle" and res.usage.tool_errors == 2
    assert page.read_text().strip() == "a\ndifferent line"
    assert (tmp_path / "other.md").read_text().strip() == "b"


def test_identical_repeat_after_the_nudge_wraps_up(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.txt").write_text("hello\n", encoding="utf-8")
    sb = Sandbox.of(Mount("docs", docs, writable=False))
    same = json.dumps({"path": "docs/a.txt"})
    client = FakeClient([
        _resp(tool_calls=[_tc("read_file", same, "r1")]),
        _resp(tool_calls=[_tc("read_file", same, "r2")]),
        _resp(tool_calls=[_tc("read_file", same, "r3")]),
        _resp(tool_calls=[_tc("read_file", same, "r4")]),
        _resp(content='{"stopped": true}'),
    ])
    runner = AgentRunner(client, ModelConfig(), RunnerLimits(max_steps=20, repeat_threshold=3))
    res = asyncio.run(runner.run("sys", "task", sb, name="repeat"))
    assert res.status == "max_steps" and res.stop_reason == "idle"
    assert res.data == {"stopped": True}
    assert client.calls == 5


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
    assert res.status == "max_steps" and res.stop_reason == "budget"  # the step budget ran out
    assert res.data == {"wrapped": True}
    assert res.usage.tool_calls == 2
