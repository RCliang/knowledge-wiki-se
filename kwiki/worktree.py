"""Stage builds on detached worktrees and publish with a checked fast-forward."""
import re
import subprocess
from pathlib import Path

from .gitops import IDENTITY


def git(repo: Path, *args: str) -> str:
    if not (repo / ".git").exists() and args[0] != "init":
        raise ValueError("wiki has no Git repository")
    result = subprocess.run(["git", *IDENTITY, *args], cwd=repo, capture_output=True,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout.rstrip("\n")


def initialize(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").exists():
        git(repo, "init", "-q", "-b", "main")
    if not git(repo, "rev-list", "--all", "--max-count=1"):
        git(repo, "add", "-A")
        git(repo, "commit", "--allow-empty", "-m", "stage: initial wiki")
    require_clean(repo)
    return git(repo, "rev-parse", "HEAD")


def require_clean(repo: Path) -> None:
    if git(repo, "status", "--porcelain"):
        raise ValueError("published wiki has uncommitted changes")


def revision(repo: Path, sha: str) -> str:
    if not re.fullmatch(r"[a-fA-F0-9]{4,64}", sha):
        raise ValueError("expected a hexadecimal commit ID")
    commit = git(repo, "rev-parse", "--verify", sha + "^{commit}")
    git(repo, "merge-base", "--is-ancestor", commit, "HEAD")
    return commit


def checkout(repo: Path, destination: Path, base: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "--detach", str(destination.resolve()), base)


def publish(repo: Path, base: str, target: str) -> None:
    require_clean(repo)
    if git(repo, "rev-parse", "HEAD") != base:
        raise ValueError("published wiki changed since staging; start a new build")
    git(repo, "merge", "--ff-only", target)


def corpus_id(repo: Path, ref: str = "HEAD") -> str | None:
    value = git(repo, "show", "-s", "--format=%(trailers:key=Kwiki-Run,valueonly)", ref).strip()
    return value if re.fullmatch(r"[0-9a-f]{32}", value) else None


def rollback(repo: Path, sha: str) -> str:
    target = revision(repo, sha)
    base = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", target + "^{tree}")
    args = ["commit-tree", tree, "-p", base, "-m", f"rollback: {target}"]
    previous = corpus_id(repo, target)
    if previous:
        args.extend(["-m", f"Kwiki-Run: {previous}"])
    commit = git(repo, *args)
    publish(repo, base, commit)
    return commit
