"""The channels a question can arrive by, as one shape: what reaches the service from Feishu, Slack
or an adapter of one's own, and what leaves the service for them.

A channel is an adapter — Feishu's, Slack's, a community one — plus the shared plumbing every
adapter is plugged into: the `ConversationHub` that keeps a question from being answered twice or
out of turn, and the `ChannelManager` that starts, reloads and stops each connection. Nothing here
imports a platform SDK: an adapter loads its own, and only when it is started, so a service without
Slack installed still serves every other channel.
"""
from .base import (Adapter, AdapterStatus, DeliveryError, DeliveryHandle, IncomingQuestion,
                   PendingMessage, ReplyScope)
from .formatting import FormattedAnswer, ShownPage, ShownSource, cleaned, format_answer, for_card, title_of
from .hub import ConversationHub
from .manager import ChannelManager

#: The adapters the service knows, in the order the settings page lists them. Nothing is imported
#: from an adapter's platform here; the adapter itself does that, and only when started.
ADAPTERS = ("feishu", "slack")


def adapter_for(name: str):
    """The adapter class named, or None when no adapter of that name is known. Imported here, at
    call time, so that importing this package costs no platform SDK."""
    if name == "feishu":
        from .feishu import FeishuAdapter
        return FeishuAdapter
    if name == "slack":
        from .slack import SlackAdapter
        return SlackAdapter
    return None


def is_available(name: str) -> bool:
    """Whether the adapter named is known at all, installed or not."""
    return name in ADAPTERS


__all__ = ["Adapter", "AdapterStatus", "DeliveryError", "DeliveryHandle", "IncomingQuestion",
           "PendingMessage", "ReplyScope", "ADAPTERS", "adapter_for", "is_available",
           "FormattedAnswer", "ShownPage", "ShownSource", "cleaned", "format_answer", "for_card",
           "title_of", "ConversationHub", "ChannelManager"]
