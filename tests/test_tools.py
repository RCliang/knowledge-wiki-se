"""Tests for kwiki.tools (sandbox, overlay CoW, markdown validation, pagination)."""

import pytest

from kwiki.tools import Mount, Sandbox, ToolError


def _valid_page(slug: str, body: str = "- Fact A [source: d1 | as-of: 2024-01-01]") -> str:
    return f"---\nname: {slug}\ndescription: test page\n---\n## Overview\n{body}\n"


def test_path_traversal_and_readonly_blocked(tmp_path):
    docs, wiki = tmp_path / "docs", tmp_path / "wiki"
    (docs).mkdir()
    (docs / "a.txt").write_text("hello\nworld\n", encoding="utf-8")
    sb = Sandbox.of(Mount("docs", docs, writable=False), Mount("wiki", wiki, writable=False))

    with pytest.raises(ToolError):
        sb.read_file("../secret.txt")
    with pytest.raises(ToolError):
        sb.read_file("/etc/passwd")
    with pytest.raises(ToolError):
        sb.dispatch("write_file", {"path": "wiki/a.md", "content": _valid_page("a")})
    assert [s["function"]["name"] for s in sb.tool_specs()] == ["list_dir", "read_file", "grep_search"]


def test_overlay_cow_and_validation(tmp_path):
    wiki, overlay = tmp_path / "wiki", tmp_path / "overlay"
    (wiki / "entities").mkdir(parents=True)
    (wiki / "_schema.md").write_text("---\nname: _schema\ndescription: schema\n---\nrules\n", encoding="utf-8")
    (wiki / "entities" / "acme.md").write_text(_valid_page("acme"), encoding="utf-8")

    sb = Sandbox.of(Mount("wiki", wiki, writable=True, overlay=overlay, validate_markdown=True))

    # _schema.md is protected
    with pytest.raises(ToolError):
        sb.write_file("wiki/_schema.md", "hacked")

    # bad slug rejected
    with pytest.raises(ToolError):
        sb.write_file("wiki/entities/中文名.md", _valid_page("中文名"))

    # name mismatch rejected
    with pytest.raises(ToolError):
        sb.write_file("wiki/entities/acme.md", _valid_page("other"))

    # patch lands in overlay, leaving base untouched
    res = sb.patch_file("wiki/entities/acme.md", "- Fact A", "- Fact A\n- Fact B")
    assert "patched" in res
    assert "Fact B" not in (wiki / "entities" / "acme.md").read_text(encoding="utf-8")
    assert "Fact B" in (overlay / "entities" / "acme.md").read_text(encoding="utf-8")
    assert "Fact B" in sb.read_file("wiki/entities/acme.md")
    assert "Fact B" in sb.grep_search("Fact B", "wiki")


def test_missing_dir_and_dotted_slug_do_not_need_a_retry(tmp_path):
    docs, wiki = tmp_path / "docs", tmp_path / "wiki"
    docs.mkdir()
    (docs / "a.txt").write_text("hello\n", encoding="utf-8")
    wiki.mkdir()
    sb = Sandbox.of(
        Mount("docs", docs, writable=False),
        Mount("wiki", wiki, writable=True, validate_markdown=True),
    )

    missing = sb.list_dir("wiki/entities")
    assert "does not exist" in missing
    assert "docs/<batch>/" in missing
    assert "does not exist" in sb.list_dir("docs/batch-16")
    assert "does not exist" in sb.grep_search("order", "docs/batch-16")

    content = "---\nname: qwen3.5\ndescription: model card\n---\n\nA fact.\n"
    res = sb.write_file("wiki/entities/qwen3.5.md", content)
    assert "qwen3-5.md" in res
    written = (wiki / "entities" / "qwen3-5.md").read_text(encoding="utf-8")
    assert "name: qwen3-5\n" in written
    assert not (wiki / "entities" / "qwen3.5.md").exists()

    dotted = "---\nname: prd-process-monitoring-v4.1\ndescription: prd\n---\n\nA fact.\n"
    res = sb.write_file("wiki/entities/prd-process-monitoring-v4.1.md", dotted)
    assert "prd-process-monitoring-v4-1.md" in res

    with pytest.raises(ToolError, match="Do not retry this filename"):
        sb.write_file("wiki/entities/中文名.md", _valid_page("中文名"))


def test_read_pagination(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "long.txt").write_text("\n".join(f"line {i}" for i in range(1, 251)), encoding="utf-8")
    sb = Sandbox.of(Mount("docs", docs, writable=False))

    part1 = sb.read_file("docs/long.txt", start_line=1, end_line=100)
    assert "lines 1-100 of 250" in part1
    assert "start_line=101" in part1
    part2 = sb.read_file("docs/long.txt", start_line=201, end_line=300)
    assert "lines 201-250 of 250" in part2


def test_a_denied_path_is_outside_the_read_view_entirely(tmp_path):
    """The increment's model never sees the index: reading it is refused, listing the mount
    hides it, searching finds no match of it — and writing it is outside the scope."""
    import pytest
    from kwiki.tools import Mount, Sandbox, ToolError

    base = tmp_path / "base"
    base.mkdir()
    (base / "_index.md").write_text("the index holds CONFLICT: words and [[links]]\n", encoding="utf-8")
    (base / "page.md").write_text("a page with words\n", encoding="utf-8")
    sandbox = Sandbox.of(Mount("wiki", base, writable=True, allowed_paths={"page.md"},
                               denied_reads=frozenset({"_index.md"})))

    with pytest.raises(ToolError, match="not the model's to read"):
        sandbox.read_file("wiki/_index.md")
    listing = sandbox.list_dir("wiki")
    assert "_index.md" not in listing and "page.md" in listing  # hidden from the listing
    assert "words" not in sandbox.grep_search("CONFLICT", "wiki")  # no match of it is said
    assert "a page with words" in sandbox.grep_search("words", "wiki")
    with pytest.raises(ToolError, match="outside this task's view"):
        sandbox.grep_search("words", "wiki/_index.md")
    with pytest.raises(ToolError, match="outside the scope"):
        sandbox.write_file("wiki/_index.md", "the model tries to write it\n")
    said = sandbox.list_dir("wiki/_index.md")
    assert "does not exist" in said  # missing to whoever looks
