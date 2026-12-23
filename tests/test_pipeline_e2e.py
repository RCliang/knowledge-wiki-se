"""End-to-end skeleton test: preprocess -> 5-stage pipeline (with FakeLLM) -> resume -> read-only QA."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from kwiki import preprocess, query
from kwiki.config import Config, ModelConfig, RunnerLimits
from kwiki.pipeline import Pipeline, PipelineAborted


def _resp(content: str = "", tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    usage = SimpleNamespace(prompt_tokens=20, completion_tokens=10, prompt_tokens_details=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=usage)


def _tc(name: str, args: dict, tc_id: str = "c1"):
    return SimpleNamespace(id=tc_id, function=SimpleNamespace(name=name, arguments=json.dumps(args, ensure_ascii=False)))


def the_question(content: str) -> str:
    """What the user asked, without the lines a search of the wiki put under it."""
    return content.split("\n\n【按这个问题检索到的候选】", 1)[0]


class ScriptedLLM:
    """Stateless fake server that inspects the task/messages and drives each pipeline role cleanly."""

    def __init__(self, fail_extract_once: bool = False):
        self.fail_extract_once = fail_extract_once
        self.extract_failures = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, messages, tools=None, **kwargs):
        sys_msg = messages[0]["content"]
        user_msg = messages[1]["content"]
        tool_turns = sum(1 for m in messages if m["role"] == "tool")

        # Extractor
        if "文档提取 Agent" in sys_msg:
            if self.fail_extract_once and "batch-02" in user_msg:
                self.extract_failures += 1
                raise RuntimeError("simulated GPU OOM")
            if tool_turns == 0:
                if "batch-01" in user_msg:
                    content = (
                        "---\nname: acme\ndescription: Acme 服务档案\naliases: [\"Acme\"]\n"
                        "metadata:\n  type: service\n---\n"
                        "## 指标\n- FY2023 EBITDA 2.24 亿美元（公司口径）。[source: doc-a | as-of: 2024-02-28]\n"
                    )
                else:
                    content = (
                        "---\nname: acme\ndescription: Acme 服务档案\naliases: [\"艾克米\"]\n"
                        "metadata:\n  type: service\n---\n"
                        "## 指标\n- FY2023 EBITDA 1.98 亿美元（分析师口径）。[source: doc-b | as-of: 2024-05-14]\n"
                    )
                return _resp(tool_calls=[_tc("write_file", {"path": "wiki/entities/acme.md", "content": content})])
            return _resp('```json\n{"documents_filed": ["doc"], "memories_written": ["wiki/entities/acme.md"], "top_gaps": []}\n```')

        # Resolver
        if "缺口补全 Agent" in sys_msg:
            return _resp('```json\n{"resolved": 0, "unresolvable": 0, "still_open": 0, "memories_written": []}\n```')

        # Analyzer
        if "核验与补全 Agent" in sys_msg:
            return _resp('```json\n{"summary": "verified", "memories_written": []}\n```')

        # Organizer
        if "全局整理 Agent" in sys_msg:
            if tool_turns == 0:
                idx = "## 阅读指引\n- [[acme]] — Acme 财务与口径冲突\n\n## Entities\n- [[acme]] — Acme 公司\n"
                skill = "---\nname: deal-wiki\ndescription: Acme 知识库\n---\n请先阅读 _index.md。\n"
                return _resp(tool_calls=[
                    _tc("write_file", {"path": "wiki/_index.md", "content": idx}, "c1"),
                    _tc("write_file", {"path": "wiki/SKILL.md", "content": skill}, "c2"),
                ])
            return _resp('```json\n{"index_entries": 1, "changes": ["wrote _index.md and SKILL.md"]}\n```')

        # Read-only Q&A
        if "只读问答的技术分析师 Agent" in sys_msg:
            if tool_turns == 0:
                return _resp(tool_calls=[_tc("read_file", {"path": "wiki/entities/acme.md"})])
            return _resp("存在口径冲突：公司口径 2.24 亿美元 [source: doc-a | as-of: 2024-02-28]，分析师口径 1.98 亿美元 [source: doc-b | as-of: 2024-05-14]。")

        raise AssertionError(f"unexpected prompt: {sys_msg[:80]}")


def test_full_pipeline_abort_resume_and_qa(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "doc_a_2024-02-28.md").write_text("Acme FY2023 adjusted EBITDA was $224M.\n", encoding="utf-8")
    (raw / "doc_b_2024-05-14.md").write_text("Analyst estimates Acme EBITDA at $198M.\n", encoding="utf-8")

    # small batch_tokens so the 2 docs land in 2 separate batches (exercises concurrent overlay + merge)
    cfg = Config(
        workspace=tmp_path / "ws",
        raw_dir=raw,
        batch_tokens=150,
        chars_per_token=1.0,
        max_concurrency=2,
        retries=1,
        git_snapshots=True,
        limits=RunnerLimits(max_steps=10),
        models={r: ModelConfig(model="fake-qwen") for r in ("extract", "resolve", "analyze", "organize", "qa")},
    )
    docs = preprocess.preprocess_dir(raw, cfg.docs_dir)
    assert len(docs) == 2

    # First run: batch-02 fails extraction -> retries once -> aborts pipeline
    failing_llm = ScriptedLLM(fail_extract_once=True)
    with pytest.raises(PipelineAborted) as exc:
        asyncio.run(Pipeline(cfg, client_factory=lambda _: failing_llm).run())
    assert failing_llm.extract_failures == 2  # 1 initial + 1 retry
    run_id = next(cfg.runs_dir.iterdir()).name
    assert run_id in str(exc.value)

    # Resume with healthy LLM: skips already-extracted batch-01, completes stages 1-5
    healthy_llm = ScriptedLLM(fail_extract_once=False)
    report = asyncio.run(Pipeline(cfg, client_factory=lambda _: healthy_llm).run(resume_run_id=run_id))
    assert report["batches_expected"] == 2
    assert report["batches_extracted"] == 2
    assert report["batches_analyzed"] == 2
    assert report["organized"] is True
    assert report["lint_blocking"] == {}

    # Both batches' facts survived the concurrent overlay merge
    acme = (cfg.wiki_dir / "entities" / "acme.md").read_text(encoding="utf-8")
    assert "2.24 亿美元" in acme and "1.98 亿美元" in acme
    assert "Acme" in acme and "艾克米" in acme

    # Read-only Q&A works
    qa_res = asyncio.run(query.ask("Acme 的 EBITDA 是多少？", cfg, client_factory=lambda _: healthy_llm))
    assert qa_res.status == "ok"
    assert "2.24" in qa_res.text and "1.98" in qa_res.text
