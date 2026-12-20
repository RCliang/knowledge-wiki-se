"""What the notification settings decide: who is told, of what, and how.

Targets are registered in the deployment's configuration — their ids, their types, and the names
of the environment variables that hold their credentials. The page chooses among them: which are
active, which events they take, how much they show. What the variables hold is resolved here, at
load, and never leaves this module as itself: not into a log, not into a diagnostic, not into an
answer — only the senders see it, and only to send.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

#: The events a target may subscribe to, as the plan names them.
EVENTS = ("conflict.added", "decision.stale", "build.failed")

#: What each type of target needs, and how it is reached.
TYPES = {"feishu": ("recipient_env",), "webhook": ("url_env", "secret_env")}


@dataclass(frozen=True)
class Target:
    """One registered target, as the senders take it: who it is, what it takes, and how it is
    reached. `recipient`, `url` and `secret` are resolved from the environment and are shown to
    no one; `problem`, when set, says why this target cannot serve and is shown instead."""
    id: str
    type: str                      # feishu / webhook
    events: tuple[str, ...] = ()
    detail: str = "summary"        # summary / detailed
    enabled: bool = True
    recipient: str = ""
    url: str = ""
    secret: str = ""
    problem: str = ""

    def as_shown(self) -> dict:
        """The target as the page and the logs may show it: everything but what it is reached
        with. An address, an id, a key — none of them is the page's to see."""
        return {"id": self.id, "type": self.type, "events": list(self.events),
                "detail": self.detail, "enabled": self.enabled, "problem": self.problem}


def _events_of(given: dict) -> tuple[tuple[str, ...], str]:
    """The events a target subscribes to, as named — with the ones not of this world refused."""
    named = tuple(str(item) for item in (given.get("events") or []))
    unknown = [name for name in named if name not in EVENTS]
    if unknown:
        return (), f"未知的事件类型：{'、'.join(unknown)}"
    return named, ""


def _resolve(given: dict, needs: tuple[str, ...], env: dict) -> tuple[str, str, str, str]:
    """The credentials a target is reached with, read from the environment by the names the
    configuration gives. A name the environment does not answer for is a problem named aloud —
    never an empty credential sent anywhere."""
    resolved = {}
    for need in needs:
        name = str(given.get(need) or "")
        if not name:
            return "", "", "", f"{need} 未配置"
        resolved[need] = str(env.get(name, ""))
    missing = [f"环境变量 {given[need]} 未设置" for need in needs if not resolved[need]]
    if missing:
        return "", "", "", "、".join(missing)
    return (resolved.get("recipient_env", ""), resolved.get("url_env", ""),
            resolved.get("secret_env", ""), "")


def targets(cfg, env=None) -> list[Target]:
    """Every registered target as it stands, problems and all — an empty list when notifications
    are off. A target with a problem keeps its shape and carries the problem: the page shows it,
    the senders skip it, the rest go on."""
    env = dict(os.environ if env is None else env)
    section = getattr(cfg, "notifications", None) or {}
    if not section.get("enabled"):
        return []
    stood: list[Target] = []
    for given in section.get("targets") or []:
        if not isinstance(given, dict):
            continue
        identity = str(given.get("id") or "")
        kind = str(given.get("type") or "")
        problem = "目标缺少 id" if not identity else ""
        if kind not in TYPES:
            problem = problem or f"未知的目标类型：{kind or '（空）'}"
            stood.append(Target(identity, kind, problem=problem))
            continue
        events, said = _events_of(given)
        problem = problem or said
        recipient, url, secret, unresolved = _resolve(given, TYPES[kind], env)
        problem = problem or unresolved
        stood.append(Target(
            identity, kind, events, str(given.get("detail") or "summary"),
            bool(given.get("enabled", True)), recipient, url, secret, problem))
    # one id standing twice is ambiguous for both of them: whichever delivers, the other's tasks
    # would answer to it too
    counts = [target.id for target in stood if target.id]
    doubled = {identity for identity in counts if counts.count(identity) > 1}
    if doubled:
        stood = [replace(target, problem=target.problem or f"目标 id {target.id} 重复")
                 if target.id in doubled else target for target in stood]
    return stood


def serving(stood: list[Target]) -> list[Target]:
    """The targets that can serve right now: enabled, well-formed, and reached."""
    return [target for target in stood if not target.problem and target.enabled]


def config_version_of(cfg) -> str:
    """What marks one configuration of the targets against the next: the settings section itself,
    digested — a target's old tasks end when the section moves under them."""
    import hashlib
    section = getattr(cfg, "notifications", None) or {}
    return hashlib.sha256(repr(sorted((section or {}).items(), key=str)).encode()).hexdigest()[:24]


__all__ = ["EVENTS", "Target", "targets", "serving", "config_version_of"]
