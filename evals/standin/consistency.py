"""Do the entrances of a running service agree on an answer? One question is asked the way the page
asks it (the stream of /api/query), the way the MCP tools do (by the client the integrations guide
documents), and the answer is formatted as a chat channel's card would format it. The verdict on
whether the knowledge base holds the answer has to be the same from all three.

Usage:
    python -m evals.standin.consistency http://127.0.0.1:8098 <mcp read token> "Who reviewed the book?"

The service needs `mcp_token` set, and the `mcp` package installed. The exit status is 0 when the
three agree and 1 when they do not.
"""
import argparse
import asyncio
import json
import sys

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from kwiki.channels.formatting import format_answer
from kwiki.query import unanswered


def from_the_page(base, question):
    """The events the page's stream gives, and the answer as the page showed it being written."""
    events, written = [], []
    with httpx.Client(trust_env=False, timeout=180) as client:
        with client.stream("POST", base + "/api/query", json={"question": question}) as response:
            assert response.status_code == 200, response.status_code
            for line in response.iter_lines():
                if line.startswith("data: "):
                    event = json.loads(line[6:])
                    events.append(event)
                    if event["type"] == "answer_delta":
                        written.append(event["text"])
    final = [event for event in events if event["type"] == "answer"][-1]
    return {"status": final["status"], "text": final["text"], "unanswered": unanswered(final["text"]),
            "shown_as_written": "".join(written) == final["text"],
            "sources": [source["doc_slug"] for source in final.get("sources", [])],
            "pages": final.get("pages", [])}, final


async def from_the_mcp(base, token, question):
    """What the MCP tools tell a caller: the example of the integrations guide, as written there."""
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + token}, trust_env=False,
                                  timeout=httpx2.Timeout(30.0, read=300.0)) as http_client:
        transport = streamable_http_client(base + "/mcp", http_client=http_client)
        async with Client(transport) as client:
            asked = (await client.call_tool("ask_question", {"question": question})).structured_content
            taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            again = 0
            while taken["state"] != "done" and again < 6:  # still queued or being answered: fetch again later
                taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
                again += 1
            return {"state": taken["state"], "answer": taken.get("answer"), "unanswered": taken.get("unanswered"),
                    "sources": [source.get("doc_slug") for source in taken.get("sources", [])],
                    "pages": taken.get("pages", []), "fetched_again": again}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("base", help="where the service runs, as http://127.0.0.1:8098")
    parser.add_argument("token", help="the service's mcp_token")
    parser.add_argument("question")
    args = parser.parse_args()
    page, event = from_the_page(args.base, args.question)
    card = format_answer(args.question, event)
    mcp = asyncio.run(from_the_mcp(args.base, args.token, args.question))
    verdicts = [page["unanswered"], mcp["unanswered"], card.state == "unanswered"]
    agree = verdicts[0] == verdicts[1] == verdicts[2] and page["text"] == mcp["answer"] == event["text"]
    print(json.dumps({"page": page, "card": {"state": card.state}, "mcp": mcp, "agree": agree},
                     ensure_ascii=False, indent=1))
    return 0 if agree else 1


if __name__ == "__main__":
    sys.exit(main())
