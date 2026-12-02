"""Tests for kwiki.merge and kwiki.lint."""

from kwiki import lint, merge


def test_union_merge_preserves_both_batches_and_unions_aliases(tmp_path):
    base = tmp_path / "wiki"
    (base / "entities").mkdir(parents=True)
    initial = (
        "---\nname: acme\ndescription: Acme\naliases: [\"Acme\"]\n---\n"
        "## Financials\n- Revenue 100M [source: d0 | as-of: 2024-01-01]\n"
    )
    (base / "entities" / "acme.md").write_text(initial, encoding="utf-8")

    o1, o2 = tmp_path / "o1", tmp_path / "o2"
    (o1 / "entities").mkdir(parents=True)
    (o2 / "entities").mkdir(parents=True)
    (o1 / "entities" / "acme.md").write_text(
        "---\nname: acme\ndescription: Acme\naliases: [\"Acme\", \"Acme, Inc.\"]\n---\n"
        "## Financials\n- Revenue 100M [source: d0 | as-of: 2024-01-01]\n"
        "- EBITDA 20M [source: d1 | as-of: 2024-02-01]\n",
        encoding="utf-8",
    )
    (o2 / "entities" / "acme.md").write_text(
        "---\nname: acme\ndescription: Acme\naliases: [\"Acme\", \"艾克米\"]\n---\n"
        "## Financials\n- Revenue 100M [source: d0 | as-of: 2024-01-01]\n"
        "- Debt 50M [source: d2 | as-of: 2024-03-01]\n"
        "## Risks\n- Pending lawsuit [source: d2 | as-of: 2024-03-01]\n",
        encoding="utf-8",
    )

    rep = merge.merge_overlays(base, [("batch-01", o1), ("batch-02", o2)], stage="extract")
    assert "entities/acme.md" in rep.multi_writer
    merged = (base / "entities" / "acme.md").read_text(encoding="utf-8")
    assert "EBITDA 20M" in merged
    assert "Debt 50M" in merged
    assert "## Risks" in merged and "Pending lawsuit" in merged
    assert "Acme, Inc." in merged and "艾克米" in merged


def test_lint_and_sweep_stubs(tmp_path):
    wiki = tmp_path / "wiki"
    (wiki / "entities").mkdir(parents=True)
    (wiki / "_index.md").write_text("## Entities\n- [[acme]] — Acme Corp\n", encoding="utf-8")
    (wiki / "entities" / "acme.md").write_text(
        "---\nname: acme\ndescription: Acme\n---\n- Fact [source: d1 | as-of: 2024-01-01]\n",
        encoding="utf-8",
    )
    (wiki / "entities" / "acme-inc.md").write_text("MOVED TO [[acme]]\n", encoding="utf-8")
    (wiki / "entities" / "orphan-stub.md").write_text("MOVED TO [[nonexistent]]\n", encoding="utf-8")

    removed, left = lint.sweep_stubs(wiki)
    assert removed == [("entities/acme-inc.md", "acme")]
    assert left == [("entities/orphan-stub.md", "nonexistent")]
    assert not (wiki / "entities" / "acme-inc.md").exists()

    findings = lint.wiki_lint(lint.load_wiki(wiki))
    assert findings["stubs"] == ["entities/orphan-stub.md"]
    assert lint.blocking_findings(findings) == {"stubs": ["entities/orphan-stub.md"]}
