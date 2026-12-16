"""The notification side of the service: what changed, who is told, and how the telling reaches
them. The answering stays where it is — nothing here asks a model anything; a notification is
built from records that already exist, by template."""
from .events import Facts, failure_is_real, publication_facts
from .settings import EVENTS, Target, config_version_of, serving, targets

__all__ = ["EVENTS", "Facts", "Target", "config_version_of", "failure_is_real",
           "publication_facts", "serving", "targets"]
