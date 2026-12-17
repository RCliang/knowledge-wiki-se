"""What each channel is to do, as the configuration stands: the file, the environment and the old
switches read together, per channel.

The precedence is fixed: an environment switch above all, then the channel's own `enabled`, then
the old scalar a channel once had — and a channel's `enabled` set to false never falls back to an
old true. Credentials are the channel's own pair when both are given, the pair its platform's sync
already uses when neither is, and never one without the other. A complete `${VAR}` reference is
read from the environment; a variable that is not set, on a channel that is enabled, is a problem
named out loud — a placeholder is never handed to a platform.
"""
from __future__ import annotations

import os
import re

from ..sync.settings import credential

REFERENCE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")  # a complete reference, nothing around it


def resolved(value, env=None) -> str:
    """A credential as configured: a complete `${VAR}` reference read from the environment, or the
    value as written. A reference to a variable that is not set reads as nothing — the channel
    decides what that means, and an enabled one says so by name."""
    if isinstance(value, str) and (match := REFERENCE.match(value)):
        return (os.environ if env is None else env).get(match.group(1), "")
    return "" if value is None else str(value)


def referenced(value) -> str:
    """The variable a value is a complete reference to, or "" when it is not one."""
    if isinstance(value, str) and (match := REFERENCE.match(value)):
        return match.group(1)
    return ""


def _switch(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _own(given: dict, names: tuple, env) -> tuple[str, str, str]:
    """A credential pair of the channel's own: resolved, with a problem named when only one of the
    pair is given, or referenced variables are unset."""
    left, right = (given.get(names[0]), given.get(names[1]))
    if (left is None) != (right is None):
        return "", "", f"{names[0]} 与 {names[1]} 要成对提供"
    if left is None:
        return "", "", ""
    missing = [referenced(value) for value in (left, right)
               if referenced(value) and not resolved(value, env)]
    problem = f"环境变量 {'、'.join(missing)} 未设置" if missing else ""
    return resolved(left, env), resolved(right, env), problem


def feishu(cfg, env=None) -> dict:
    """The Feishu channel's settings: the switch in its order, whose credentials it connects as,
    and how widely it answers. The credentials are the channel's own pair when both are given and
    the sync pair when neither is; a pair of its own is never mixed with the sync pair's other
    half."""
    env = os.environ if env is None else env
    given = dict((getattr(cfg, "channels", None) or {}).get("feishu") or {})
    switch = env.get("KW_FEISHU_BOT")
    if switch is not None:
        enabled = _switch(switch)
    elif "enabled" in given:
        enabled = _switch(given["enabled"])
    else:
        enabled = bool(getattr(cfg, "feishu_bot", False))
    app_id, app_secret, problem = _own(given, ("app_id", "app_secret"), env)
    if not problem and "app_id" not in given:  # nothing of its own: the sync pair, as sync reads it
        sync_feishu = dict((getattr(cfg, "sync", None) or {}).get("feishu") or {})
        app_id, app_secret = (credential(sync_feishu.get("app_id", "")),
                              credential(sync_feishu.get("app_secret", "")))
    if not problem and enabled and not (app_id and app_secret):
        problem = ("app_id 和 app_secret 都没有配置" if not (app_id or app_secret)
                   else "app_id 和 app_secret 要成对配置")
    return {"enabled": enabled and not problem, "app_id": app_id, "app_secret": app_secret,
            "problem": problem, "public_url": getattr(cfg, "public_url", "") or "",
            "reply_scope": str(given.get("reply_scope") or "p2p")}


def slack(cfg, env=None) -> dict:
    """The Slack channel's settings: the tokens it connects with, and how widely it answers. An
    enabled channel names the workspaces it may serve — an empty list is refused — and a channel
    that answers mentions names the channels it may answer in."""
    env = os.environ if env is None else env
    given = dict((getattr(cfg, "channels", None) or {}).get("slack") or {})
    enabled = _switch(given.get("enabled", False))
    bot_token, app_token, problem = _own(given, ("bot_token", "app_token"), env)
    workspaces = [str(item) for item in (given.get("allowed_workspaces") or [])]
    channels_list = [str(item) for item in (given.get("allowed_channels") or [])]
    reply_scope = str(given.get("reply_scope") or "dm")
    if not problem and enabled and not (bot_token and app_token):
        problem = ("bot_token 和 app_token 都没有配置" if not (bot_token or app_token)
                   else "bot_token 和 app_token 要成对配置")
    if not problem and enabled and not workspaces:
        problem = "启用时允许的工作区不能为空"
    if not problem and reply_scope == "dm_and_mention" and not channels_list:
        problem = "开启频道回复（dm_and_mention）还需配置频道列表"
    return {"enabled": enabled and not problem, "bot_token": bot_token, "app_token": app_token,
            "problem": problem, "public_url": getattr(cfg, "public_url", "") or "",
            "reply_scope": reply_scope, "allowed_workspaces": workspaces,
            "allowed_channels": channels_list}


SETTINGS = {"feishu": feishu, "slack": slack}


def of(name: str, cfg, env=None) -> dict:
    """The settings of the channel named, or {} when no channel of that name is known."""
    return SETTINGS.get(name, lambda cfg, env=None: {})(cfg, env)
