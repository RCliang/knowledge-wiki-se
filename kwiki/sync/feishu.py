"""Read versioned Docx blocks using a tenant access token."""
import asyncio
import re
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

import httpx

from .settings import DocList, DriveFolder, Feishu, WikiSpace, credential


class FeishuError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f"Feishu {code}: {message}")


def timestamp(raw):
    return datetime.fromtimestamp(int(raw), timezone.utc).isoformat() if raw else None


class FeishuConnector:
    def __init__(self, config: Feishu, client: httpx.AsyncClient):
        self.config = config
        self.client = client
        self.token = ""

    async def request(self, path: str, *, body=None, **params) -> dict:
        for attempt in range(3):
            if not self.token:
                app_id, secret = credential(self.config.app_id), credential(self.config.app_secret)
                if not app_id or not secret:
                    raise ValueError("missing Feishu application credentials")
                resp = await self.client.post("auth/v3/tenant_access_token/internal",
                                              json={"app_id": app_id, "app_secret": secret})
                resp.raise_for_status()
                data = resp.json()
                if data["code"]:
                    raise FeishuError(data["code"], data.get("msg"))
                self.token = data["tenant_access_token"]
            response = await self.client.request("GET" if body is None else "POST", path, params=params, json=body,
                                                 headers={"Authorization": "Bearer " + self.token})
            if response.status_code == 429 and attempt < 2:
                await asyncio.sleep(min(30, int(response.headers.get("Retry-After", "1"))))
                continue
            data = response.json()
            if data.get("code") in (99991663, 99991668) and attempt < 2:
                self.token = ""
                continue
            if data.get("code"):
                raise FeishuError(data["code"], data.get("msg"))
            response.raise_for_status()
            return data["data"]
        raise ValueError("Feishu retry limit reached")

    async def pages(self, path, key, **params) -> AsyncIterator[dict]:
        seen = set()
        while True:
            data = await self.request(path, **params)
            for item in data[key]:
                yield item
            if not data.get("has_more"):
                return
            token = data.get("page_token")
            if not token or token in seen:
                raise ValueError("incomplete Feishu pagination")
            params["page_token"] = token
            seen.add(token)

    async def inventory(self) -> dict:
        # Enumeration must finish before the caller infers any removals.
        found = {}
        for source in self.config.sources:
            if isinstance(source, DocList):
                for token in source.tokens:
                    found.setdefault(token, {})
            elif isinstance(source, DriveFolder):
                folders = [source.folder_token]
                visited = set()
                while folders:
                    folder = folders.pop()
                    if folder in visited:
                        continue
                    visited.add(folder)
                    async for f in self.pages("drive/v1/files", "files", folder_token=folder):
                        if f["type"] == "folder" and source.recursive:
                            folders.append(f["token"])
                        elif f["type"] == "docx":
                            found.setdefault(f["token"], {"url": f["url"], "edit_time": timestamp(f.get("modified_time"))})
            elif isinstance(source, WikiSpace):
                parents = [source.root_node_token]
                visited = set()

                def record(node):
                    if node["obj_type"] == "docx":
                        found[node["obj_token"]] = {"node_token": node["node_token"],
                            "edit_time": timestamp(node.get("obj_edit_time"))}

                if source.root_node_token:
                    root = await self.request("wiki/v2/spaces/get_node", token=source.root_node_token)
                    if str(root["node"]["space_id"]) != source.space_id:
                        raise ValueError("root node belongs to another space")
                    record(root["node"])
                while parents:
                    parent = parents.pop()
                    if parent in visited:
                        continue
                    visited.add(parent)
                    params = {"parent_node_token": parent} if parent else {}
                    async for n in self.pages(f"wiki/v2/spaces/{source.space_id}/nodes", "items", **params):
                        record(n)
                        if source.recursive and n.get("has_child"):
                            parents.append(n["node_token"])
        inventory = {}
        for token, info in found.items():
            if not re.fullmatch(r"[A-Za-z0-9]+", token):
                raise ValueError("invalid Feishu document token")
            try:
                data = await self.request(f"docx/v1/documents/{token}")
            except FeishuError as exc:
                if exc.code in (1770002, 1770003):  # missing or deleted document
                    continue
                raise
            doc = data["document"]
            inventory[token] = {**info, "title": doc["title"], "revision_id": int(doc["revision_id"])}
        missing_urls = [token for token, meta in inventory.items() if not meta.get("url")]
        for i in range(0, len(missing_urls), 200):
            batch = missing_urls[i:i+200]
            data = await self.request("drive/v1/metas/batch_query", body={
                "request_docs": [{"doc_token": token, "doc_type": "docx"} for token in batch], "with_url": True})
            metas = {meta["doc_token"]: meta for meta in data["metas"]}
            for token in batch:
                meta = metas.get(token, {})
                if not meta.get("url"):
                    raise ValueError(f"missing Feishu document URL for {token}")
                info = inventory[token]
                url = meta["url"]
                if info.get("node_token"):
                    url = urlsplit(url)._replace(path="/wiki/" + info["node_token"], query="", fragment="").geturl()
                info["url"] = url
                info["edit_time"] = info.get("edit_time") or timestamp(meta.get("latest_modify_time"))
        return inventory

    async def content(self, token, info):
        blocks = {b["block_id"]: b async for b in self.pages(f"docx/v1/documents/{token}/blocks", "items",
                  document_revision_id=info["revision_id"], page_size=500)}
        return markdown(blocks, token, info["url"])


def markdown(blocks, root, url):
    def render(key):
        b = blocks[key]
        children = [render(child) for child in b.get("children", [])]
        child_text = "\n".join(filter(None, children))
        if "page" in b:
            return child_text
        for kind in ("text", *(f"heading{i}" for i in range(1, 10)), "bullet", "ordered", "code", "quote", "todo"):
            if kind not in b:
                continue
            parts = []
            for e in b[kind].get("elements", []):
                run = e.get("text_run", {})
                value = run.get("content")
                if value is None:
                    mention = e.get("mention_doc", {})
                    value = mention.get("url") or e.get("equation", {}).get("content") or "[内嵌元素]"
                style = run.get("text_element_style", {})
                if style.get("bold"):
                    value = "**" + value + "**"
                if style.get("italic"):
                    value = "*" + value + "*"
                link = style.get("link", {}).get("url")
                parts.append(f"[{value}]({unquote(link)})" if link else value)
            value = "".join(parts)
            if kind.startswith("heading"):
                value = "#" * min(6, int(kind[7:])) + " " + value
            elif kind == "code":
                value = chr(96)*3 + "\n" + value + "\n" + chr(96)*3
            else:
                prefix = {"quote": "> ", "bullet": "- ", "ordered": "1. ",
                          "todo": "- [x] " if b[kind].get("style", {}).get("done") else "- [ ] "}
                value = prefix.get(kind, "") + value
            if child_text and kind in ("bullet", "ordered", "todo"):
                child_text = "\n".join("    " + line for line in child_text.splitlines())
            return "\n".join(filter(None, [value, child_text]))
        if "table" in b:
            width = b["table"]["property"]["column_size"]
            cells = [v.replace("\n", "<br>").replace("|", "\\|") for v in children]
            rows = ["| " + " | ".join(cells[i:i+width]) + " |" for i in range(0, len(cells), width)]
            rows.insert(1, "|" + "---|" * width)
            return "\n".join(rows)
        if "callout" in b or "quote_container" in b:
            return "\n".join("> " + line for line in child_text.splitlines())
        if child_text or "table_cell" in b:
            return child_text
        kind = next((k for k, v in b.items() if isinstance(v, dict)), "block")
        return f"[内嵌 {kind}]({url}#{key})"
    return render(root)
