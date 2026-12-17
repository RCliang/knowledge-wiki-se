"""The manager of the channels: what starts, reloads and stops each connection, and what that
leaves to be seen.

One channel is worked on by one thing at a time: a reload, a reconnect or a stop runs to its end
before the next begins, per channel. Every start hands the adapter a generation, one more than the
last, so what belongs to an old connection can be told apart from what belongs to the new one. When
a channel's credentials or receiving scope change, the questions its old connection had in flight
are cancelled rather than delivered onto the new one's targets.
"""
from __future__ import annotations

import asyncio
import logging
import threading

from .base import Adapter, AdapterStatus, IncomingQuestion

log = logging.getLogger(__name__)

#: What a change of means the old connection's work must not be delivered onto the new one's
#: targets: the credentials it connects as, and the range of who and where it answers.
TRUSTED = ("app_id", "app_secret", "bot_token", "app_token", "verification_token",
           "reply_scope", "allowed_workspaces", "allowed_channels")


class ChannelManager:
    """Keeps the adapters and their place in the service: applies a channel's configuration as a
    start, a reload or a stop; answers for how each channel stands; and hands the hub each
    adapter's questions, on the service's own loop, so no adapter blocks its platform on us."""

    def __init__(self, hub, adapters: dict[str, Adapter], *, loop: asyncio.AbstractEventLoop | None = None):
        self._hub, self._adapters, self._loop = hub, dict(adapters), loop
        self._generations: dict[str, int] = {}
        self._applied: dict[str, dict] = {}              # the configuration each channel now runs on
        self._serial = {name: threading.RLock() for name in self._adapters}
        self._reconnecting: set[str] = set()             # a reconnect asked for, not yet carried out

    def channels(self) -> list[str]:
        """The channels this service knows, in the order they are listed."""
        return list(self._adapters)

    def apply(self, name: str, config: dict, force: bool = False) -> AdapterStatus:
        """Starts, reloads or stops the channel as its configuration says, and says how it stands.
        Called on the service's loop; one channel's changes are made one at a time."""
        with self._serial[name]:
            if self._loop is None:
                self._loop = asyncio.get_running_loop()
            adapter = self._adapters[name]
            if not config.get("enabled"):
                self._applied.pop(name, None)
                self._generations.pop(name, None)
                adapter.stop()
                return self.status_of(name)
            if not adapter.is_available():
                # an enabled channel without its SDK says what to install and starts nothing
                self._applied.pop(name, None)
                self._generations.pop(name, None)
                adapter.stop()
                return self.status_of(name)
            previous = self._applied.get(name)
            if previous is not None and previous == config and not force:
                return self.status_of(name)  # the same again: the connection is left as it is
            if previous is not None and any(previous.get(key) != config.get(key) for key in TRUSTED):
                self._hub.cancel_channel(name)  # the old connection's answers are not the new one's to deliver
            generation = self._generations.get(name, 0) + 1
            self._generations[name] = generation
            if previous is None:
                adapter.start(config, self._submit(name), generation)
            else:
                adapter.reload(config, self._submit(name), generation)
            self._applied[name] = dict(config)
            return self.status_of(name)

    def reconnect(self, name: str) -> str:
        """Asks for the channel to be connected again as it is configured — a broken connection
        mended, nothing else. Asked twice before it is done, the two are one. A channel that is not
        running has nothing to reconnect."""
        with self._serial[name]:
            if name not in self._applied:
                return "disabled"
            if name in self._reconnecting:
                return "merged"
            self._reconnecting.add(name)
        if self._loop is None or self._loop.is_closed():
            with self._serial[name]:
                self._reconnecting.discard(name)
            return "disabled"
        self._loop.call_soon_threadsafe(self._reconnect, name)
        return "started"

    def _reconnect(self, name: str) -> None:
        try:
            self.apply(name, self._applied[name], force=True)  # asked for by name: connect again
        except Exception:
            log.exception("the %s channel could not be reconnected", name)
        finally:
            with self._serial[name]:
                self._reconnecting.discard(name)

    def test(self, name: str, config: dict) -> AdapterStatus:
        """Checks the configuration against the platform, as it stands: identity, scopes,
        reachability. Nothing is started, nothing is sent, nothing is changed."""
        return self._adapters[name].test_connection(config)

    def status_of(self, name: str) -> AdapterStatus:
        """How one channel stands: enabled as its configuration says, installed as its SDK allows,
        and connected only as its own connection confirms."""
        adapter, applied = self._adapters[name], self._applied.get(name)
        if applied is None:
            installed = adapter.is_available()
            return AdapterStatus(name, enabled=False, installed=installed,
                                 state="disabled" if installed else "missing_dependency",
                                 detail="" if installed else f"pip install {getattr(adapter, 'install_hint', name)}")
        standing = adapter.status()
        return AdapterStatus(name, enabled=True, installed=adapter.is_available(),
                             state=standing.state, detail=standing.detail)

    def status(self) -> list[AdapterStatus]:
        """How every channel stands, in the order they are listed."""
        return [self.status_of(name) for name in self._adapters]

    def stop(self) -> None:
        """Puts every connection away, in order, for the service to shut down. The adapters release
        their own timers, threads and tasks; what they still had in flight is cancelled with them."""
        for name in self._adapters:
            with self._serial[name]:
                self._applied.pop(name, None)
                self._generations.pop(name, None)
                self._reconnecting.discard(name)
                try:
                    self._adapters[name].stop()
                except Exception:
                    log.exception("the %s channel could not be stopped", name)

    def _submit(self, name: str):
        """What an adapter is handed: a question comes in, and is placed on the service's loop to
        be answered there. It returns at once — a platform waits three seconds for its event to be
        acknowledged, and the model is not one of them."""
        adapter = self._adapters[name]

        def on_question(question: IncomingQuestion) -> None:
            loop = self._loop
            if loop is None or loop.is_closed():
                log.error("a question on %s arrived with no loop to answer it on", name)
                return
            future = asyncio.run_coroutine_threadsafe(self._hub.take(adapter, question), loop)

            def settled(done):
                try:
                    done.result()
                except asyncio.CancelledError:
                    pass
                except Exception:
                    log.exception("a question on %s could not be seen through", name)

            future.add_done_callback(settled)

        return on_question
