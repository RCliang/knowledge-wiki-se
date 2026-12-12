"""Tasks that never finished on their own (cut off by the step limit, stopped by a guard, an extractor that
wrote nothing) must not pass as success."""
import asyncio

import pytest

from kwiki import preprocess
from kwiki.config import Config, ModelConfig, RunnerLimits
from kwiki.pipeline import Pipeline, PipelineAborted

from test_pipeline_e2e import ScriptedLLM, _resp, _tc

DOC_B = "docs/doc-b-2024-05-14.md"
ACME = ("---\nname: acme\ndescription: Acme 服务档案\nmetadata:\n  type: service\n---\n"
        "## 指标\n- FY2023 EBITDA 1.98 亿美元（分析师口径）。[source: doc-b | as-of: 2024-05-14]\n")


class DriftingLLM(ScriptedLLM):
    """batch-02's agent misbehaves in one chosen way; everything else behaves like ScriptedLLM."""

    def __init__(self, stage, mode):
        super().__init__()
        self.stage, self.mode, self.turns = stage, mode, 0

    async def _create(self, messages, tools=None, **kwargs):
        system, task = messages[0]["content"], messages[1]["content"]
        marker = {"extract": "文档提取 Agent", "analyze": "核验与补全 Agent"}[self.stage]
        if marker in system and "batch-02" in task and tools is not None:
            self.turns += 1
            if self.mode == "budget":  # never stops working on its own, and varies its calls so no guard trips
                return _resp(tool_calls=[_tc("read_file", {"path": DOC_B, "start_line": self.turns})])
            if self.mode == "idle":  # extract does its one write, then keeps re-reading the same file
                if self.turns == 1 and self.stage == "extract":
                    return _resp(tool_calls=[_tc("write_file", {"path": "wiki/entities/acme.md", "content": ACME})])
                return _resp(tool_calls=[_tc("read_file", {"path": DOC_B})])
            if self.turns == 1:  # "empty": reads once, then reports success without having written anything
                return _resp(tool_calls=[_tc("read_file", {"path": DOC_B})])
            return _resp('```json\n{"summary": "done", "memories_written": []}\n```')
        return await super()._create(messages, tools, **kwargs)


def build(folder, model, **overrides):
    raw = folder / "raw"
    raw.mkdir(parents=True)
    (raw / "doc_a_2024-02-28.md").write_text("Acme FY2023 adjusted EBITDA was $224M.\n", encoding="utf-8")
    (raw / "doc_b_2024-05-14.md").write_text("Analyst estimates Acme EBITDA at $198M.\n", encoding="utf-8")
    cfg = Config(
        workspace=folder / "ws", raw_dir=raw, batch_tokens=150, chars_per_token=1.0, max_concurrency=2, retries=1,
        limits=RunnerLimits(max_steps=6),
        models={r: ModelConfig(model="fake-qwen") for r in ("extract", "resolve", "analyze", "organize", "qa")},
        **overrides,
    )
    preprocess.preprocess_dir(raw, cfg.docs_dir)
    return Pipeline(cfg, client_factory=lambda _: model)


def test_step_limit_cutting_off_an_extractor_aborts_after_the_retry(tmp_path):
    model = DriftingLLM("extract", "budget")
    with pytest.raises(PipelineAborted) as exc:
        asyncio.run(build(tmp_path, model).run())
    assert "batch-02: hit the step limit (6 tool calls)" in str(exc.value)
    assert "limits.max_steps" in str(exc.value)
    assert model.turns == 12  # both attempts ran out of steps; neither was merged
    assert not (tmp_path / "ws/wiki/entities/acme.md").exists()


def test_extractor_that_wrote_nothing_fails(tmp_path):
    with pytest.raises(PipelineAborted) as exc:
        asyncio.run(build(tmp_path, DriftingLLM("extract", "empty")).run())
    assert "batch-02: wrote no wiki files" in str(exc.value)


def test_guard_stopping_a_spin_is_reported_but_counts_as_done(tmp_path):
    report = asyncio.run(build(tmp_path, DriftingLLM("extract", "idle")).run())
    assert report["failures"] == []
    assert report["stopped_early"] == [{"stage": "extract", "task": "batch-02"}]
    assert report["lint_blocking"] == {}
    acme = (tmp_path / "ws/wiki/entities/acme.md").read_text(encoding="utf-8")
    assert "1.98 亿美元" in acme  # the write it made before spinning survived the merge


def test_step_limit_in_analysis_follows_the_analyzer_failure_policy(tmp_path):
    report = asyncio.run(build(tmp_path, DriftingLLM("analyze", "budget")).run())
    assert [f["stage"] for f in report["failures"]] == ["analyze"]
    assert "step limit" in report["failures"][0]["reason"]
    with pytest.raises(PipelineAborted, match="analysis failed"):
        asyncio.run(build(tmp_path / "strict", DriftingLLM("analyze", "budget"),
                          abort_on_analyzer_failure=True).run())
    report = asyncio.run(build(tmp_path / "idle", DriftingLLM("analyze", "idle")).run())
    assert report["failures"] == []
    assert report["stopped_early"] == [{"stage": "analyze", "task": "batch-02"}]
