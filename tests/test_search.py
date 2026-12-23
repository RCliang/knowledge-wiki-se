"""Finding where in the wiki a question is answered before the model is asked, and the command line
asking with what it finds."""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import yaml

from kwiki import __main__ as cli
from kwiki.search import HEAD, LEADS, LINE_ROOM, ROOM, Index, Retrieval, asked, block, told, words


def page(name, description, body, aliases=()):
    """A wiki page as the pipeline writes them: frontmatter, then sections of one-fact lines."""
    head = f"---\nname: {name}\ndescription: {description}\n"
    if aliases:
        head += f"aliases: [{', '.join(aliases)}]\n"
    return head + "metadata:\n  type: service\n---\n\n" + body


ORDER = page("order-service", "订单核心服务的职责、接口契约与超时口径冲突", (
    "## 接口与契约\n\n"
    "- 核心创建接口 `POST /api/v2/orders`，重复提交返回错误码 `ORD_409_DUPLICATE`。[source: design-order-v2 | as-of: 2026-03-15]\n"
    "- 创建订单必传 `idempotency_key`，幂等窗口为 24 小时。[source: design-order-v2 | as-of: 2026-03-15]\n"
    "- 订单未支付时在 30 分钟后自动关单。[source: prd-order-v2 | as-of: 2026-03-10]\n"
    "- 订单的支付回调若失败，重试与关单时间以设计文档为准。[source: design-order-v2 | as-of: 2026-03-15]\n\n"
    "## 指标与冲突\n\n"
    "- CONFLICT: prd-order-v2 要求支付回调超时后 30 分钟自动关单；design-order-v2 配置的是 15 分钟。[source: prd-order-v2 | as-of: 2026-03-10]\n"
    "\n```\nPOST /api/v2/orders/legacy 语义化版本后的旧路径，已下线\n```\n"), aliases=("订单服务", "OMS"))
PAYMENT = page("payment-service", "支付服务的回调契约与重试", (
    "## 接口与事件\n\n"
    "- 支付回调失败后最多重试 5 次，指数退避。[source: payspec-9 | as-of: 2026-03-15]\n"
    "- 支付成功后发布 `payment.succeeded` 事件，供 [[order-service]] 消费。[source: design-order-v2 | as-of: 2026-03-15]\n"),
    aliases=("支付服务",))
WIKI = {
    "_index.md": "## 阅读指引\n- [[order-service]] — 下单链路的入口\n",
    "_schema.md": "## 规则\n\n每条事实一行，以 [source: …] 结尾。\n",
    "SKILL.md": "---\nname: deal-wiki\ndescription: 订单知识库\n---\n请先阅读 _index.md，再按实体类型浏览。\n",
    "entities/order-service.md": ORDER,
    "entities/payment-service.md": PAYMENT,
    "escalations.md": page("escalations", "需要拉齐口径的冲突", (
        "## 1. 自动关单时间冲突\n\n"
        "- CONFLICT: prd-order-v2 要求未支付订单 30 分钟后自动关单；design-order-v2 配置为 15 分钟。[source: prd-order-v2 | as-of: 2026-03-10]\n")),
    "open_questions/review.md": page("review", "2026-03-20 评审会遗留的未决问题", (
        "- 订单服务的关单时间以哪份文档为准？待产品拍板。[source: review | as-of: 2026-03-20]\n")),
}


def line_of(path, part):
    """The number of the line of a page that holds `part`."""
    return next(number for number, text in enumerate(WIKI[path].splitlines(), 1) if part in text)


@pytest.fixture
def index():
    return Index(WIKI)


# --- what a question is cut into -------------------------------------------------------------------


def test_words_are_identifiers_and_their_parts_and_pairs_of_chinese_characters():
    assert words("order-service 的超时策略") == ["order-service", "order", "service", "的超", "超时", "时策", "策略"]
    assert words("订单核心服务（OMS）") == ["oms", "订单", "单核", "核心", "心服", "服务"]
    assert words("the") == ["the"]  # one word on its own is not split any further


def test_what_asks_weighs_nothing_and_what_only_holds_a_sentence_together_weighs_less():
    assert asked("订单服务是什么？") == {"订单": 1, "单服": 1, "服务": 1, "务是": 0.4}  # 是什 and 什么 only ask
    assert asked("怎么的了") == {} and asked("的了 吗") == {}
    assert asked("What is the idempotency window?") == {"idempotency": 1, "window": 1}
    assert asked("idempotency_key") == {"idempotency_key": 1, "idempotency": 1, "key": 1}


# --- what a question finds -------------------------------------------------------------------------


def test_a_question_naming_a_page_is_answered_by_its_line_with_the_place_to_read(index):
    best = index.search("订单服务的超时策略是什么")[0]
    assert (best.path, best.section) == ("entities/order-service.md", "指标与冲突")
    assert best.number == line_of("entities/order-service.md", "CONFLICT: prd-order-v2 要求支付回调") and "CONFLICT" in best.text
    assert best.score >= index.search("订单服务的超时策略是什么")[1].score


@pytest.mark.parametrize("question, path, part", [
    ("OMS 的幂等窗口是多久", "entities/order-service.md", "幂等窗口为 24 小时"),  # an alias
    ("ORD_409_DUPLICATE 是什么错误", "entities/order-service.md", "ORD_409_DUPLICATE"),  # an error code
    ("POST /api/v2/orders 需要传哪些字段", "entities/order-service.md", "ORD_409_DUPLICATE"),  # an API path
    ("What is the idempotency window?", "entities/order-service.md", "幂等窗口为 24 小时"),  # in English
    ("支付回调失败了会重试几次", "entities/payment-service.md", "最多重试 5 次"),  # as it would be asked in a chat
    ("2026-03-20 评审会遗留了什么", "open_questions/review.md", "2026-03-20 评审会遗留的未决问题"),  # a page's description
    ("未支付订单多久自动关单", "escalations.md", "未支付订单 30 分钟后自动关单"),  # a root file that holds facts
])
def test_a_question_finds_the_line_that_answers_it(index, question, path, part):
    hit = index.search(question)[0]
    assert (hit.path, hit.number) == (path, line_of(path, part)) and part in hit.text


def test_a_page_that_is_only_named_is_where_to_start_reading(index):
    best = index.search("介绍一下订单服务")[0]
    assert (best.path, best.number) == ("entities/order-service.md", line_of("entities/order-service.md", "description:"))
    assert best.text == "订单核心服务的职责、接口契约与超时口径冲突"


def test_one_page_gives_its_two_best_lines_before_the_others_give_theirs():
    many = {
        "entities/order-service.md": page("order-service", "订单服务的档案", (
            "- 订单服务的降级开关由配置 `order.degrade.enabled` 控制，默认打开。[source: a | as-of: 2026-01-01]\n"
            "- 订单服务依赖的库存服务没有降级开关，这是上线前的高优风险。[source: b | as-of: 2026-01-01]\n"
            "- 订单服务的大促降级预案在架构评审中被否决，原因是大促流量下库存超卖。[source: c | as-of: 2026-01-01]\n"),
            aliases=("订单服务",)),
        "entities/inventory-service.md": page("inventory-service", "库存服务的档案",
                                              "- 库存服务的降级开关尚未上线。[source: d | as-of: 2026-01-01]\n"),
        "entities/payment-service.md": page("payment-service", "支付服务的档案", (
            "- 支付服务的降级开关默认关闭，要联系值班负责人在配置中心手工打开，变更前通知到每一个依赖方。"
            "[source: e | as-of: 2026-01-01]\n")),
    }
    assert [hit.path for hit in Index(many).search("订单服务的降级开关")] == [
        "entities/order-service.md", "entities/order-service.md", "entities/inventory-service.md",
        "entities/payment-service.md", "entities/order-service.md"]


def test_a_page_that_is_the_only_one_to_match_gives_all_the_leads():
    one = {"entities/order-service.md": page("order-service", "订单服务", "".join(
        f"- 第 {n} 条关于幂等窗口的说明。[source: a | as-of: 2026-01-01]\n" for n in range(10)))}
    assert [hit.number for hit in Index(one).search("幂等窗口")] == list(range(8, 16))  # all eight leads


@pytest.mark.parametrize("question", ["今天天气怎么样", "那第二个呢", "hello world", "", "？？？"])
def test_a_question_the_wiki_does_not_speak_to_finds_nothing(index, question):
    assert index.search(question) == []


def test_what_a_line_only_says_in_its_sources_does_not_count(index):
    assert index.search("payspec-9") == []  # named in a [source: …] only


def test_the_root_pages_that_are_read_not_searched_and_fenced_code_are_left_out(index):
    assert index.search("阅读指引") == [] and index.search("实体类型") == []
    assert index.search("语义化版本") == []  # only said inside a code fence
    assert index.search("/api/v2/orders/legacy")[0].text.startswith("- 核心创建接口")  # the nearest path there is
    assert {line[0] for line in index.lines if "/" not in line[0]} == {"escalations.md"}


def test_a_table_row_that_only_marks_its_columns_is_not_a_line():
    wide = {"entities/table.md": page("table", "指标表", "## 指标\n\n| 指标 | 值 |\n|---|---|\n| 幂等窗口 | 24 小时 |\n")}
    found = Index(wide).search("幂等窗口")[0]
    assert found.text == "| 幂等窗口 | 24 小时 |"


def test_no_more_leads_than_asked_for(index):
    assert len(index.search("订单支付回调超时后多久关单")) <= LEADS
    assert len(index.search("订单支付回调超时后多久关单", limit=1)) == 1


# --- how what was found is said --------------------------------------------------------------------


def test_leads_are_cut_lines_and_only_as_many_as_fit_the_room():
    long = {"entities/long.md": page("long", "很长的页面", "".join(
        f"- 第 {n} 条关于幂等窗口的说明，{'很长' * 150}。[source: doc | as-of: 2026-01-01]\n" for n in range(8)))}
    text = block(Index(long).search("幂等窗口"))
    head, *leads = text.splitlines()
    assert head == HEAD and len(leads) == 5  # eight were found; five cut lines are what the room holds
    assert [lead.split(" ", 1)[0] for lead in leads] == [f"{n}." for n in range(1, 6)]
    assert all(lead.split(" ", 1)[1].startswith("wiki/entities/long.md:") and lead.endswith("…") for lead in leads)
    assert sum(len(lead.split(" ", 1)[1]) for lead in leads) <= ROOM and all(
        len(lead) <= len("8. wiki/entities/long.md:999 ") + LINE_ROOM + len("…") for lead in leads)
    assert block([]) == ""


def test_the_trace_is_told_what_the_search_found(index):
    assert told([]).startswith("没有匹配")
    best = index.search("ORD_409_DUPLICATE")
    assert told(best) == f"1 条候选，最相关的是 wiki/entities/order-service.md:{best[0].number}"


# --- keeping the index ------------------------------------------------------------------------------


def test_the_index_is_kept_from_question_to_question_and_made_again_when_the_wiki_changes():
    finding = Retrieval()
    assert finding.hits("v1", WIKI, "OMS 的幂等窗口是多久")[0].path == "entities/order-service.md"
    finding.hits("v1", WIKI, "支付回调失败了会重试几次")
    assert finding.built == 1
    later = {**WIKI, "entities/other.md": page("other", "另一个服务", "- 幂等窗口为 72 小时。[source: doc | as-of: 2026-01-01]\n")}
    assert "entities/other.md" in [hit.path for hit in finding.hits("v2", later, "幂等窗口")]
    assert finding.built == 2


def test_questions_asked_together_make_the_index_once():
    finding = Retrieval()
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda _: finding.hits("v1", WIKI, "OMS 的幂等窗口是多久"), range(16)))
    assert finding.built == 1 and {hits[0].path for hits in found} == {"entities/order-service.md"}


def test_a_wiki_of_a_thousand_pages_is_indexed_in_seconds_and_asked_at_once():
    pages = {f"entities/service-{n}.md": page(f"service-{n}", f"服务 service-{n} 的档案", "".join(
        f"- 第 {m} 条记录说明服务 service-{n} 的例行检查结果，一切正常。[source: log-{n} | as-of: 2026-01-01]\n"
        for m in range(40))) for n in range(1000)}
    pages["entities/needle.md"] = page("needle", "被问到的那一个", "- 幂等窗口为 72 小时。[source: doc | as-of: 2026-01-01]\n")
    started = time.perf_counter()
    index = Index(pages)
    # every bullet line, every page's description, and the needle's own line; a second when written
    assert len(index.lines) == 40 * 1000 + len(pages) + 1 and time.perf_counter() - started < 10
    started = time.perf_counter()
    assert index.search("幂等窗口是多久")[0].path == "entities/needle.md"
    assert time.perf_counter() - started < 0.5


# --- the command line -------------------------------------------------------------------------------


def test_the_command_line_asks_with_what_the_search_finds(tmp_path, monkeypatch, capsys):
    for name, text in WIKI.items():
        (tmp_path / "ws" / "wiki").joinpath(name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "ws" / "wiki" / name).write_text(text, encoding="utf-8")
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "ws"), "retries": 0, "default_model": {
        "base_url": "http://127.0.0.1:9/v1", "api_key": "test-key"}}), encoding="utf-8")
    monkeypatch.setenv("KW_CONFIG", str(settings))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")  # a proxy of the machine's own would answer for the port
    found = [{"path": "entities/order-service.md", "line": line_of("entities/order-service.md", "ORD_409_DUPLICATE")}]

    assert cli.main(["query", "ORD_409_DUPLICATE 是什么错误", "--json"]) == 1  # nothing answers on that port
    shown = json.loads(capsys.readouterr().out)
    assert shown["status"] == "failed"
    assert [{key: lead[key] for key in ("path", "line")} for lead in shown["leads"]] == found

    monkeypatch.setenv("KW_QA_RETRIEVE", "false")
    assert cli.main(["query", "ORD_409_DUPLICATE 是什么错误", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["leads"] is None  # off: the question is asked as it stands
