import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from ..storage import read_json, write_json, write_text


class SourceConnector(Protocol):
    async def inventory(self) -> dict: ...
    async def content(self, token: str, info: dict) -> str: ...


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def apply_plan(room: Path, plan: dict):
    # Idempotent replay after interruption. History contains the original bytes from planning.
    for slug, operation in plan["files"].items():
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("invalid manifest doc_slug")
        if "previous" in operation:
            rev = int(operation["revision"])
            write_text(room / "history" / slug / f"rev_{rev}.txt", operation["previous"])
        dest = room / "docs" / (slug + ".txt")
        if operation["text"] is None:
            dest.unlink(missing_ok=True)
        else:
            write_text(dest, operation["text"])
    write_json(room / "manifest.json", plan["manifest"])
    (room / "pending-sync.json").unlink(missing_ok=True)


def recover(room: Path):
    pending = read_json(room / "pending-sync.json")
    if pending is not None:
        apply_plan(room, pending)


async def synchronize(room: Path, source: SourceConnector, dry_run=False) -> dict:
    if not dry_run:
        recover(room)
    elif (room / "pending-sync.json").exists():
        raise ValueError("incomplete sync requires recovery before preview")
    old = read_json(room / "manifest.json", {})
    inventory = await source.inventory()
    now = datetime.now(timezone.utc).isoformat()
    new = dict(old)
    files = {}
    changes = {"added": [], "modified": [], "deleted": []}
    used = {m["doc_slug"]: t for t, m in old.items()}
    for token, meta in inventory.items():
        prev = old.get(token, {})
        slug = prev.get("doc_slug") or "fs-" + token.lower()
        if slug in used and used[slug] != token:
            slug += "-" + digest(token)[:12]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("invalid document slug")
        used[slug] = token
        doc = room / "docs" / (slug + ".txt")
        if not prev and doc.exists():
            raise ValueError(f"document slug already in use: {slug}")
        active = prev.get("status") == "active" and doc.is_file()
        if active and all(prev.get(k) == v for k, v in meta.items()):
            continue
        body = (await source.content(token, meta)).strip()
        checksum = digest(body)
        record = {**meta, "provider": "feishu", "obj_type": "docx", "doc_slug": slug, "status": "active",
                  "content_sha256": checksum, "last_synced_at": now}
        new[token] = record
        title = " ".join(meta["title"].splitlines())
        header = (f"[SOURCE: {title} | provider: feishu | slug: {slug} | rev: {meta['revision_id']}"
                  f" | as-of: {(meta.get('edit_time') or now)[:10]} | url: {meta['url']}]")
        files[slug] = {"text": header + "\n\n" + body + "\n"}
        if active:
            files[slug].update(previous=doc.read_text(encoding="utf-8"), revision=prev["revision_id"])
            if checksum != prev["content_sha256"] or title != prev.get("title"):
                changes["modified"].append(slug)
        else:
            changes["added"].append(slug)
    for token, meta in old.items():
        if token in inventory or meta.get("provider") != "feishu" or meta["status"] == "deleted":
            continue
        slug = meta["doc_slug"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("invalid document slug")
        doc = room / "docs" / (slug + ".txt")
        files[slug] = {"text": None}
        if doc.exists():
            files[slug].update(previous=doc.read_text(encoding="utf-8"), revision=meta["revision_id"])
        changes["deleted"].append(slug)
        new[token] = {**meta, "status": "deleted", "last_synced_at": now}
    if files and not dry_run:
        plan = {"manifest": new, "files": files}
        write_json(room / "pending-sync.json", plan)
        apply_plan(room, plan)
    return changes
