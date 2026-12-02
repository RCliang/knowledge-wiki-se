"""Git snapshots of the wiki: one commit per pipeline stage, so every stage can be diffed and rolled back."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("kwiki.git")
IDENTITY = ["-c", "user.name=kwiki", "-c", "user.email=kwiki@localhost"]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *IDENTITY, *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")


def available() -> bool:
    return shutil.which("git") is not None


def ensure_repo(repo: Path) -> bool:
    repo = Path(repo)
    repo.mkdir(parents=True, exist_ok=True)
    if not available():
        log.warning("git not found: stage snapshots disabled")
        return False
    if not (repo / ".git").exists():
        _git(repo, "init", "-q")
    return True


def commit(repo: Path, message: str) -> str | None:
    """Commit everything in repo; returns the new commit sha, or None if there was nothing to commit."""
    repo = Path(repo)
    if not (repo / ".git").exists():
        return None
    _git(repo, "add", "-A")
    if not _git(repo, "status", "--porcelain").stdout.strip():
        return None
    res = _git(repo, "commit", "-q", "-m", message)
    if res.returncode != 0:
        log.warning("git commit failed: %s", res.stderr.strip())
        return None
    return _git(repo, "rev-parse", "HEAD").stdout.strip()
