"""Run a small, repeatable domain QA evaluation against a previously built workspace."""
from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from contextlib import ExitStack
from pathlib import Path

from kwiki import lint, query, search
from kwiki.config import load_config
from kwiki.incremental import CITATION
from kwiki.publication import pin_wiki

FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/domains"


def score(item, answer):
    missing = [value for value in item["must"] if value not in answer]
    forbidden = [value for value in item["forbid"] if value in answer]
    sources = set(CITATION.findall(answer))
    expected = set(item["sources"])
    unsupported = sorted(sources - expected)
    missing_sources = sorted(expected - sources)
    return {"passed": not (missing or forbidden or unsupported or missing_sources),
            "missing": missing, "forbidden": forbidden, "unsupported_sources": unsupported,
            "missing_sources": missing_sources}


def audit_evidence(item, pages, leads):
    expected = set(item["sources"])
    wiki = "\n".join(pages.values())
    present = set(CITATION.findall(wiki))
    # Terms such as a proper refusal are answer requirements rather than expected corpus facts.
    terms = item["must"] if expected else []
    matched = set()
    for hit in leads or []:
        matched.update(CITATION.findall(hit.text))
    return {"extraction_missing_sources": sorted(expected - present),
            "extraction_missing_terms": [term for term in terms if term not in wiki],
            "retrieval_matched_sources": sorted(expected & matched),
            "retrieval_has_source": bool(expected & matched) if expected else None}


async def evaluate(args):
    with ExitStack() as stack:
        cfg = None
        revision = None
        if args.mode == "live":
            destination = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            cfg, revision = pin_wiki(load_config(args.config), destination)
            if cfg.profile != args.suite:
                raise ValueError(f"expected a published {args.suite} workspace, found {cfg.profile}")
        name = "questions.changed.jsonl" if args.variant == "changed" else "questions.jsonl"
        path = FIXTURES / args.suite / name
        passed = total = covered = coverable = 0
        index = search.Retrieval() if cfg else None
        pages = lint.load_wiki(cfg.wiki_dir) if cfg else None
        for line in path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            if cfg:
                leads = index.for_dir(cfg.wiki_dir, item["question"]) if cfg.qa_retrieve else None
                result = await query.ask(item["question"], cfg, leads=leads)
                answer = result.text or ""
                detail = {"status": result.status, "usage": vars(result.usage),
                          "leads": [{"path": hit.path, "line": hit.number} for hit in leads or []],
                          **audit_evidence(item, pages, leads)}
                if detail["retrieval_has_source"] is not None:
                    coverable += 1
                    covered += detail["retrieval_has_source"]
            else:
                answer = item["offline_answer"]
                detail = {"status": "fixture"}
            result = score(item, answer)
            if detail["status"] not in ("fixture", "ok"):
                result["passed"] = False
            record = {"id": item["id"], "answer": answer, **detail, **result}
            print(json.dumps(record, ensure_ascii=False))
            passed += result["passed"]
            total += 1
        print(json.dumps({"suite": args.suite, "variant": args.variant, "mode": args.mode,
                          "revision": revision, "passed": passed, "total": total,
                          "retrieval_source_coverage": covered / coverable if coverable else None}))
        return 0 if passed == total else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["personal", "research", "engineering"], required=True)
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--config")
    parser.add_argument("--variant", choices=["initial", "changed"], default="initial")
    args = parser.parse_args()
    if args.mode == "live" and not args.config:
        parser.error("--mode live requires an explicit --config")
    return asyncio.run(evaluate(args))


if __name__ == "__main__":
    raise SystemExit(main())
