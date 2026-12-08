from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, List, Optional

_TRANSITIONS = {
    "FIRE": "FIRING",
    "ACK": "ACKED",
    "RESOLVE": "RESOLVED",
    "SILENCE": "SILENCED",
    "UNSILENCE": "FIRING",
}


@dataclass(frozen=True)
class NotifyEvent:
    event_id: str
    episode_id: str
    kind: str
    event_time: float
    seq: int = 0


class BoundedSet:
    """LRU-bounded dedup set. Eviction can only cost an optimization, never
    correctness: re-admitted duplicates are still rejected by the per-episode
    watermark check in NotificationMachine."""

    __slots__ = ("_od", "_capacity")

    def __init__(self, capacity: int) -> None:
        self._od: OrderedDict[str, None] = OrderedDict()
        self._capacity = max(1, capacity)

    def add_if_absent(self, key: str) -> bool:
        od = self._od
        if key in od:
            od.move_to_end(key)
            return False
        od[key] = None
        if len(od) > self._capacity:
            od.popitem(last=False)
        return True

    def __len__(self) -> int:
        return len(self._od)


class NotificationMachine:
    """Per-episode notification state with event-time ordering. An event is
    applied only when its (event_time, seq) exceeds the episode watermark, so
    historical backfill can never move a state backwards (no flapping)."""

    __slots__ = ("_state", "_seen", "applied", "duplicates", "stale")

    def __init__(self, dedup_capacity: int = 100_000) -> None:
        self._state: Dict[str, List] = {}
        self._seen = BoundedSet(dedup_capacity)
        self.applied = 0
        self.duplicates = 0
        self.stale = 0

    def apply(self, event: NotifyEvent) -> bool:
        if not self._seen.add_if_absent(event.event_id):
            self.duplicates += 1
            return False
        st = self._state.get(event.episode_id)
        if st is not None and (event.event_time, event.seq) <= (st[1], st[2]):
            self.stale += 1
            return False
        prev = st[0] if st is not None else "PENDING"
        nxt = _TRANSITIONS.get(event.kind)
        if nxt is None:
            raise ValueError(f"unknown notify event kind: {event.kind!r}")
        if st is None:
            self._state[event.episode_id] = [nxt, event.event_time, event.seq]
        else:
            st[0] = nxt
            st[1] = event.event_time
            st[2] = event.seq
        self.applied += 1
        return True

    def state_of(self, episode_id: str) -> Optional[str]:
        st = self._state.get(episode_id)
        return st[0] if st is not None else None

    def watermark_of(self, episode_id: str) -> Optional[tuple]:
        st = self._state.get(episode_id)
        return (st[1], st[2]) if st is not None else None

    def tracked_episodes(self) -> int:
        return len(self._state)
