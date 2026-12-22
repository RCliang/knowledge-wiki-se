"""A stand-in for an OpenAI-compatible model endpoint, to run the service end to end where no model
is available. Scripted: it answers by what a request asks for and by the mode file. It is for
checking the service's own behaviour — never a source of screenshots or quality figures.

Usage:
    python -m evals.standin.model --port 8097 --mode /tmp/kw-mode.txt --log /tmp/kw-requests.jsonl

Mode file, one `name=value` a line, read again for every request; rewriting it resets the counters:
    discovery=ok|truncated_once|truncated|empty|rejected   what a recommendation request returns
    answer=unanswered|answered              what a question is answered with, after one tool call
    language=en|zh                          the wording of that answer
    build=scripted                          answer a build's stages by a fixed script: one entity page
                                            a document, its lines as facts; an index of those pages
Every request is appended to the log, one JSON line each.
"""
import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CREATED = int(time.time())
lock = threading.Lock()
state = {"mode": None, "counts": {}}
args = None

# A recommendation that passes validation against the reading-notes sample (examples/reading_workspace).
RECOMMENDATION = {
    "entity_types": {"reading_group": "A group that meets to talk about a book its members are reading"},
    "relations": {"meets_about": {"from": ["reading_group"], "to": ["work"]}},
    "evidence": [
        {"kind": "type", "id": "reading_group", "name": "Reading group", "doc_slug": "reading-group-may",
         "quote": "Reading group notes, 18 May 2025"},
        {"kind": "relation", "id": "meets_about", "name": "meets about", "doc_slug": "reading-group-may",
         "quote": "We compared plans."},
    ],
}
# What a question is finally answered with, by (answer, language). The unanswered ones begin with the
# fixed phrase of their language; the answered ones cite sources of the sample they are asked on:
# the reading-notes sample in English, the engineering sample in Chinese.
ANSWERS = {
    ("unanswered", "en"): "Not in the wiki: the notes do not say who reviewed the book for the weekly.",
    ("answered", "en"): ("The book recommends **15 minutes a day, six days a week**, because recall fades within "
                         "two days [source: starlit-practice-book | as-of: 2025-01-10]. Its review reports better "
                         "results from one 60-minute session a week [source: atlas-weekly-review | as-of: 2025-02-20]. "
                         "See [[practice-length]]."),
    ("unanswered", "zh"): "知识库中未收录：知识库里没有提到订单导出的限流阈值。",
    ("answered", "zh"): "订单服务采用 Redis Cluster（16 分片）[source: design-order-v2 | as-of: 2026-04-01]。",
}
USAGE = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}


def settings():
    text = Path(args.mode).read_text(encoding="utf-8") if Path(args.mode).exists() else ""
    return dict(line.split("=", 1) for line in text.split() if "=" in line)


def completion(content=None, calls=None, reason="stop"):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = calls
    return {"id": "standin", "object": "chat.completion", "created": CREATED, "model": "standin",
            "choices": [{"index": 0, "finish_reason": reason, "message": message}], "usage": USAGE}


def chunk(delta, reason=None, usage=None):
    out = {"id": "standin", "object": "chat.completion.chunk", "created": CREATED, "model": "standin",
           "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
    if usage:
        out["usage"] = usage
    return out


def tool_call_chunks(call):
    """A tool call as the pieces a streaming endpoint sends it in: the name first, the arguments after."""
    function = call["function"]
    first = {"index": 0, "id": call["id"], "type": "function", "function": {"name": function["name"], "arguments": ""}}
    return [chunk({"role": "assistant", "tool_calls": [first]}),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": function["arguments"]}}]}),
            chunk({}, "tool_calls"), chunk({}, usage=USAGE)]


def text_chunks(text):
    """An answer in three pieces, as it would be written; the last piece carries the usage."""
    cuts = (len(text) // 3, 2 * len(text) // 3)
    out = [chunk({"content": piece}) for piece in (text[:cuts[0]], text[cuts[0]:cuts[1]], text[cuts[1]:])]
    return out + [chunk({}, "stop"), chunk({}, usage=USAGE)]


# --- a scripted build ------------------------------------------------------------------------------
# The stage a pipeline agent belongs to, by the words its system prompt always has.
STAGES = (("文档提取 Agent", "extract"), ("缺口补全 Agent", "resolve"), ("核验与补全 Agent", "analyze"),
          ("全局整理 Agent", "organize"))


def stage_of(system):
    return next((stage for words, stage in STAGES if words in system), None)


def call(name, arguments, call_id):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}


def last_calls(messages):
    """The tools the agent called on its last turn, with their arguments: none before the first."""
    for message in reversed(messages):
        if message["role"] == "assistant":
            return [(item["function"]["name"], json.loads(item["function"].get("arguments") or "{}"))
                    for item in message.get("tool_calls") or []]
    return []


def tool_results(messages):
    return [message["content"] for message in messages if message["role"] == "tool"]


def listed(text):
    """The files a list_dir answer names."""
    return re.findall(r"^(\S+\.(?:txt|md))\s+\d+ bytes", text, re.M)


def read_out(text):
    """The lines a read_file answer holds, without their numbers; none when the read failed."""
    _, _, body = text.partition("\n")
    return [re.sub(r"^\s*\d+\| ", "", line) for line in body.splitlines()] if text.startswith("[docs/") else []


def page(path, lines):
    """An entity page for one document: the document's own lines as its facts, each citing it."""
    slug = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    as_of = next((found.group(1) for found in (re.search(r"as-of:\s*(\d{4}-\d\d-\d\d)", line) for line in lines) if found), "")
    kind = "note" if "notes" in slug else "work" if "book" in slug else "person" if "interview" in slug else "topic"
    facts = [line.strip().lstrip("-*").strip() for line in lines
             if line.strip() and not line.lstrip().startswith(("#", "[SOURCE"))][:6]
    return {"path": f"wiki/entities/{slug}.md", "content": "\n".join([
        "---", f"name: {slug}", "description: " + json.dumps(facts[0][:90] if facts else slug, ensure_ascii=False),
        "metadata:", f"  type: {kind}", "---", "## From the document",
        *(f"- {fact} [source: {slug} | as-of: {as_of}]" for fact in facts), ""])}


def extract(messages):
    """The extractor's turns: list the batch's documents, read them, write a page for each, report."""
    calls, results = last_calls(messages), tool_results(messages)
    if not calls:
        return completion(None, [call("list_dir", {"path": "docs"}, "call_list")], "tool_calls")
    if calls[0][0] == "list_dir":
        names = listed(results[-1])
        return (completion(None, [call("read_file", {"path": "docs/" + name}, f"call_read{i}") for i, name in enumerate(names)],
                           "tool_calls") if names else completion("{}"))
    if calls[0][0] == "read_file":
        pages = [page(args["path"], read_out(text)) for (_, args), text in zip(calls, results[-len(calls):])
                 if read_out(text)]  # a document that could not be read gets no page
        return completion(None, [call("write_file", {"path": one["path"], "content": one["content"]}, f"call_write{i}")
                                 for i, one in enumerate(pages)], "tool_calls")
    return completion("{}")


def organize(messages):
    """The organizer's turns: list the entity pages, write an index of them, report."""
    calls, results = last_calls(messages), tool_results(messages)
    if not calls:
        return completion(None, [call("list_dir", {"path": "wiki/entities"}, "call_list")], "tool_calls")
    if calls[0][0] == "list_dir":
        slugs = [name.rsplit(".", 1)[0] for name in listed(results[-1])]
        content = "## Entities\n" + "\n".join(f"- [[{slug}]]" for slug in slugs)
        return completion(None, [call("write_file", {"path": "wiki/_index.md", "content": content}, "call_write")], "tool_calls")
    return completion(json.dumps({"index_entries": 1, "changes": ["wrote _index.md"]}))


def answer_to(body):
    """What to answer a request with: one whole completion, or the pieces of a stream."""
    messages, tools = body.get("messages") or [], body.get("tools") or []
    names = sorted(tool["function"]["name"] for tool in tools)
    last = messages[-1] if messages else {}
    mode = settings()
    with lock:
        if state["mode"] != mode:
            state.update(mode=dict(mode), counts={})
        counts = state["counts"]
        plain, streamed = None, None

        if "response_format" in body:  # the recommendation
            counts["discovery"] = counts.get("discovery", 0) + 1
            kind, want = "discovery", mode.get("discovery", "ok")
            if want == "truncated" or (want == "truncated_once" and counts["discovery"] == 1):
                plain = completion(content="", reason="length")
            elif want == "empty":  # no text at all, as a model that only reasoned would answer
                plain = completion(content="")
            elif want == "rejected":  # evidence that is in none of the documents
                plain = completion(content=json.dumps({**RECOMMENDATION, "evidence": [
                    dict(item, quote="These words are in none of the documents") for item in RECOMMENDATION["evidence"]]},
                    ensure_ascii=False))
            else:
                plain = completion(content=json.dumps(RECOMMENDATION, ensure_ascii=False))
        elif "probe" in names or last.get("tool_call_id") == "call_probe":
            kind = "probe"  # the model check; its last request carries the tool's result and no tools
            plain = (completion("KWIKI_TOOL_PROBE_RESULT") if last.get("role") == "tool" else
                     completion(None, [{"id": "call_probe", "type": "function",
                                        "function": {"name": "probe", "arguments": "{}"}}], "tool_calls"))
        elif last.get("content") == "Reply OK.":
            kind, plain = "check_text", completion("OK.")
        elif stage_of(messages[0]["content"]) and mode.get("build") == "scripted":
            stage = stage_of(messages[0]["content"])
            kind = "build_" + stage
            plain = {"extract": extract, "resolve": lambda m: completion("{}"), "organize": organize}.get(
                stage, lambda m: completion("{}"))(messages)
        elif {"list_dir", "read_file", "grep_search"} & set(names):  # a question
            counts["answer"] = counts.get("answer", 0) + 1
            kind = "question"
            if last.get("role") != "tool":
                call = {"id": "call_list", "type": "function",
                        "function": {"name": "list_dir", "arguments": json.dumps({"path": "wiki"})}}
                streamed = tool_call_chunks(call) if body.get("stream") else None
                plain = None if body.get("stream") else completion(None, [call], "tool_calls")
            else:
                streamed = text_chunks(ANSWERS[(mode.get("answer", "unanswered"), mode.get("language", "en"))])
        else:
            kind, plain = "other", completion("{}")
        with Path(args.log).open("a", encoding="utf-8") as log:
            log.write(json.dumps({"at": time.time(), "kind": kind, "stream": bool(body.get("stream")), "tools": names,
                                  "messages": len(messages), "mode": mode}) + "\n")
    return plain, streamed


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        plain, streamed = answer_to(body)
        data, kind = ((json.dumps(plain, ensure_ascii=False), "application/json") if plain is not None else
                      ("".join("data: " + json.dumps(piece, ensure_ascii=False) + "\n\n" for piece in streamed)
                       + "data: [DONE]\n\n", "text/event-stream"))
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data.encode("utf-8"))))
        self.end_headers()
        self.wfile.write(data.encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--mode", required=True, help="the mode file, read again for every request")
    parser.add_argument("--log", required=True, help="where every request is appended, one JSON line each")
    args = parser.parse_args()
    print(f"stand-in model on http://127.0.0.1:{args.port}/v1; mode {args.mode}; log {args.log}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
