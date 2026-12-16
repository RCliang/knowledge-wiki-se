"""The notification side of the service: what changed, who is told, and how the telling reaches
them. The answering stays where it is — nothing here asks a model anything; a notification is
built from records that already exist, by template."""
from .events import Facts, failure_is_real, publication_facts
from .settings import EVENTS, Target, config_version_of, serving, targets
from .summaries import Message, failure_summaries, publish_summaries
from .feishu import FeishuSender, card_of
from .worker import Worker

__all__ = ["EVENTS", "Facts", "Message", "Target", "Worker", "card_of", "config_version_of",
           "failure_is_real", "failure_summaries", "publication_facts", "publish_summaries",
           "serving", "targets", "FeishuSender"]
