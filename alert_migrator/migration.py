from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from .episodes import Episode, EpisodeStore
from .rules import AlertRule


@dataclass(frozen=True)
class RuleMigration:
    """Explicit, reviewed mapping from one rule semantics to another.
    `selector` matches on episode group labels and routes split rules."""

    source: str
    target: str
    selector: Mapping[str, str] = field(default_factory=dict)

    def matches(self, ep: Episode) -> bool:
        return all(ep.group_labels.get(k) == v for k, v in self.selector.items())


@dataclass(frozen=True)
class Violation:
    code: str
    message: str


class MigrationPlan:
    def __init__(self, migrations: Iterable[RuleMigration]) -> None:
        self._by_source: Dict[str, List[RuleMigration]] = {}
        for m in migrations:
            self._by_source.setdefault(m.source, []).append(m)

    def __len__(self) -> int:
        return sum(len(v) for v in self._by_source.values())

    def sources(self) -> Iterable[str]:
        return self._by_source.keys()

    def resolve(self, ep: Episode) -> Optional[RuleMigration]:
        for m in self._by_source.get(ep.fingerprint, ()):
            if m.matches(ep):
                return m
        return None

    @classmethod
    def from_dict(cls, data: Iterable[Mapping]) -> "MigrationPlan":
        return cls(
            RuleMigration(
                source=m["source"],
                target=m["target"],
                selector=m.get("selector", {}),
            )
            for m in data
        )


def validate_plan(
    old_rules: Iterable[AlertRule],
    new_rules: Iterable[AlertRule],
    plan: MigrationPlan,
) -> List[Violation]:
    """Static checks on a migration plan. Any violation means the plan could
    silently merge different semantics or orphan live episodes."""
    violations: List[Violation] = []
    old_by_fp = {r.fingerprint(): r for r in old_rules}
    new_by_fp = {r.fingerprint(): r for r in new_rules}
    old_names: Dict[str, str] = {r.name: fp for fp, r in old_by_fp.items()}

    for fp, rule in new_by_fp.items():
        old_fp = old_names.get(rule.name)
        if old_fp is not None and old_fp != fp and old_fp not in set(plan.sources()):
            violations.append(
                Violation(
                    "SILENT_MERGE_RISK",
                    f"rule {rule.name!r} changed semantics ({old_fp} -> {fp}) "
                    "without an explicit migration mapping",
                )
            )

    for m_src in plan.sources():
        if m_src not in old_by_fp:
            violations.append(Violation("UNKNOWN_SOURCE", f"mapping source {m_src} matches no old rule"))
    for m_list in plan._by_source.values():
        for m in m_list:
            if m.target not in new_by_fp:
                violations.append(Violation("UNKNOWN_TARGET", f"mapping target {m.target} matches no new rule"))

    for src, m_list in plan._by_source.items():
        seen: List[Tuple[frozenset, str]] = []
        for m in m_list:
            key = frozenset(m.selector.items())
            for prev_key, prev_target in seen:
                if key == prev_key and m.target != prev_target:
                    violations.append(
                        Violation(
                            "AMBIGUOUS_SPLIT",
                            f"source {src} has overlapping selectors routing to both "
                            f"{prev_target} and {m.target}",
                        )
                    )
            seen.append((key, m.target))

    for fp, rule in old_by_fp.items():
        upgraded = any(r.semantics() == rule.semantics() for r in new_by_fp.values())
        if not upgraded and fp not in set(plan.sources()):
            violations.append(
                Violation(
                    "ORPHANED_RULE",
                    f"old rule {rule.name!r} ({fp}) disappears with no migration "
                    "mapping; its episodes would lose their rule",
                )
            )
    return violations


@dataclass
class MigrationStats:
    migrated: int = 0
    merged: int = 0
    unmapped: int = 0
    unmapped_episode_ids: List[str] = field(default_factory=list)


def apply_plan(
    store: EpisodeStore,
    plan: MigrationPlan,
    new_rules: Iterable[AlertRule],
    now: float,
) -> MigrationStats:
    """Migrate live episodes according to `plan`. Episodes without a matching
    mapping are kept untouched (never dropped), so no real incident can lose
    its context during migration."""
    new_by_fp = {r.fingerprint(): r for r in new_rules}
    stats = MigrationStats()
    for ep in list(store.episodes()):
        m = plan.resolve(ep)
        if m is None:
            if ep.fingerprint not in new_by_fp:
                stats.unmapped += 1
                stats.unmapped_episode_ids.append(ep.id)
            continue
        target = new_by_fp.get(m.target)
        if target is None:
            stats.unmapped += 1
            stats.unmapped_episode_ids.append(ep.id)
            continue
        before = len(store)
        store.migrate(ep, target, now)
        stats.migrated += 1
        if len(store) < before:
            stats.merged += 1
    return stats
