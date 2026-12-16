"""The notification side of the service: what changed, who is told, and how the telling reaches
them. The answering stays where it is — nothing here asks a model anything; a notification is
built from records that already exist, by template."""
from .delivery import Queue, Record, message_of
from .events import Facts, failure_is_real, publication_facts
from .settings import EVENTS, Target, config_version_of, serving, targets
from .summaries import Message, failure_summaries, publish_summaries, sample_for, stale_pruned
from .feishu import FeishuSender, card_of
from .notifier import Notifier
from .webhook import WebhookSender, body_of, checked, reason_code, signature_of
from .worker import Worker

__all__ = ["EVENTS", "Facts", "Message", "Queue", "Record", "Target", "WebhookSender", "Worker", "body_of",
           "card_of", "config_version_of", "failure_is_real", "failure_summaries",
           "Notifier", "checked", "publication_facts", "publish_summaries", "reason_code",
           "sample_for", "serving", "signature_of", "stale_pruned",
           "message_of", "targets", "FeishuSender"]
