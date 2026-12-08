from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Dict, Iterable, Mapping, Optional, Tuple

from .rules import AlertRule

MAX_LINEAGE = 32


class EpisodeStatus(str, Enum):
    OPEN = "OPEN"
    ACKED = "ACKED"
    RESOLVED = "RESOLVED"
    RETIRED = "RETIRED"


def group_key(labels: Mapping[str, str]) -> str:
    canonical = json.dumps(dict(sorted(labels.items())), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def episode_id(fingerprint: str, gkey: str) -> str:
    return hashlib.sha256(f"{fingerprint}/{gkey}".encode("utf-8")).hexdigest()[:24]


class Episode:
    """A single incident episode. `id` is stable for life; migration re-keys
    the episode under a new rule fingerprint but never drops its context."""

    __slots__ = (
        "id",
        "fingerprint",
        "rule_name",
        "rule_version",
        "gkey",
        "group_labels",
        "status",
        "opened_at",
        "updated_at",
        "lineage",
        "context",
    )

    def __init__(
        self,
        id: str,
        fingerprint: str,
        rule_name: str,
        rule_version: str,
        gkey: str,
        group_labels: Mapping[str, str],
        opened_at: float,
    ) -> None:
        self.id = id
        self.fingerprint = fingerprint
        self.rule_name = rule_name
        self.rule_version = rule_version
        self.gkey = gkey
        self.group_labels = dict(group_labels)
        self.status = EpisodeStatus.OPEN
        self.opened_at = opened_at
        self.updated_at = opened_at
        self.lineage: list[Tuple[str, str]] = [(rule_version, fingerprint)]
        self.context: dict = {}

    def retarget(self, rule: AlertRule, now: float) -> None:
        fp = rule.fingerprint()
        self.lineage.append((rule.version, fp))
        if len(self.lineage) > MAX_LINEAGE:
            del self.lineage[: len(self.lineage) - MAX_LINEAGE]
        self.fingerprint = fp
        self.rule_name = rule.name
        self.rule_version = rule.version
        self.updated_at = now


class EpisodeStore:
    """Indexes episodes by (semantic fingerprint, group key). Two rules that
    merely share a name can never resolve to the same episode, so different
    semantics never silently merge."""

    __slots__ = ("_by_key", "_by_id")

    def __init__(self) -> None:
        self._by_key: Dict[Tuple[str, str], Episode] = {}
        self._by_id: Dict[str, Episode] = {}

    def __len__(self) -> int:
        return len(self._by_id)

    def get(self, ep_id: str) -> Optional[Episode]:
        return self._by_id.get(ep_id)

    def find(self, fingerprint: str, gkey: str) -> Optional[Episode]:
        return self._by_key.get((fingerprint, gkey))

    def get_or_create(
        self, rule: AlertRule, group_labels: Mapping[str, str], now: float
    ) -> Tuple[Episode, bool]:
        fp = rule.fingerprint()
        gkey = group_key(group_labels)
        ep = self._by_key.get((fp, gkey))
        if ep is not None:
            return ep, False
        ep = Episode(episode_id(fp, gkey), fp, rule.name, rule.version, gkey, group_labels, now)
        self._by_key[(fp, gkey)] = ep
        self._by_id[ep.id] = ep
        return ep, True

    def migrate(self, ep: Episode, rule: AlertRule, now: float) -> Episode:
        """Move `ep` onto `rule`'s fingerprint, preserving id, context and
        lineage. If an episode already exists at the target key the two are
        merged explicitly (caller opted in via a migration mapping)."""
        old_key = (ep.fingerprint, ep.gkey)
        ep.retarget(rule, now)
        new_key = (ep.fingerprint, ep.gkey)
        existing = self._by_key.get(new_key)
        if existing is not None and existing is not ep:
            existing.lineage.extend(ep.lineage)
            if len(existing.lineage) > MAX_LINEAGE:
                del existing.lineage[: len(existing.lineage) - MAX_LINEAGE]
            existing.context.setdefault("merged_episode_ids", []).append(ep.id)
            existing.context = {**ep.context, **existing.context}
            ep.context = {}
            existing.updated_at = now
            self._by_key.pop(old_key, None)
            self._by_id.pop(ep.id, None)
            ep.status = EpisodeStatus.RETIRED
            return existing
        self._by_key.pop(old_key, None)
        self._by_key[new_key] = ep
        return ep

    def episodes(self) -> Iterable[Episode]:
        return self._by_id.values()
