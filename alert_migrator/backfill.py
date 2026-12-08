from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional

from .notify import NotificationMachine, NotifyEvent


@dataclass
class BackfillStats:
    events: int = 0
    applied: int = 0
    duplicates: int = 0
    stale: int = 0
    episodes: int = 0
    seconds: float = 0.0
    notifications_sent: int = 0


class BackfillEngine:
    """Streaming backfill processor. Memory stays bounded: events are consumed
    one at a time, per-episode state is a fixed-size record, dedup is an LRU
    of fixed capacity, and the notification outbox is flushed in batches to a
    sink instead of accumulating."""

    __slots__ = ("_machine", "_flush_every", "_outbox", "_sink", "notifications_sent")

    def __init__(
        self,
        machine: NotificationMachine,
        flush_every: int = 4096,
        sink: Optional[Callable[[List[str]], None]] = None,
    ) -> None:
        self._machine = machine
        self._flush_every = max(1, flush_every)
        self._outbox: List[str] = []
        self._sink = sink
        self.notifications_sent = 0

    def _flush(self) -> None:
        if not self._outbox:
            return
        batch = self._outbox
        self._outbox = []
        if self._sink is not None:
            self._sink(batch)
        self.notifications_sent += len(batch)

    def process_stream(self, events: Iterable[NotifyEvent]) -> BackfillStats:
        stats = BackfillStats()
        machine = self._machine
        start = time.monotonic()
        for ev in events:
            stats.events += 1
            if machine.apply(ev):
                self._outbox.append(ev.episode_id)
                if len(self._outbox) >= self._flush_every:
                    self._flush()
        self._flush()
        stats.applied = machine.applied
        stats.duplicates = machine.duplicates
        stats.stale = machine.stale
        stats.episodes = machine.tracked_episodes()
        stats.seconds = time.monotonic() - start
        stats.notifications_sent = self.notifications_sent
        return stats

    def recover(self) -> float:
        """Finalize derived state after a backfill. O(episodes), no event
        history is retained so recovery never replays the log."""
        start = time.monotonic()
        for ep_id in list(self._machine._state):
            self._machine.state_of(ep_id)
        return time.monotonic() - start
