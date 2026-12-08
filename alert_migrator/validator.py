from __future__ import annotations

import json
import sys
from typing import List

from .episodes import EpisodeStore
from .migration import MigrationPlan, apply_plan, validate_plan
from .rules import AlertRule


def _rule_from_dict(d: dict) -> AlertRule:
    return AlertRule(
        name=d["name"],
        expr=d["expr"],
        severity=d.get("severity", "warning"),
        labels=d.get("labels", {}),
        annotations=d.get("annotations", {}),
        for_seconds=d.get("for_seconds", 0.0),
        version=d.get("version", "v1"),
    )


def run(plan_doc: dict) -> int:
    old_rules = [_rule_from_dict(r) for r in plan_doc.get("old_rules", [])]
    new_rules = [_rule_from_dict(r) for r in plan_doc.get("new_rules", [])]
    plan = MigrationPlan.from_dict(plan_doc.get("migrations", []))

    violations = validate_plan(old_rules, new_rules, plan)
    for v in violations:
        print(f"ERROR {v.code}: {v.message}")

    store = EpisodeStore()
    old_by_fp = {r.fingerprint(): r for r in old_rules}
    now = float(plan_doc.get("now", 0.0))
    for ep_doc in plan_doc.get("episodes", []):
        rule = old_by_fp.get(ep_doc.get("fingerprint", ""))
        if rule is None:
            matches = [r for r in old_rules if r.name == ep_doc.get("rule")]
            if not matches:
                print(f"ERROR UNKNOWN_EPISODE_RULE: {ep_doc!r}")
                violations.append(True)
                continue
            rule = matches[0]
        store.get_or_create(rule, ep_doc.get("group_labels", {}), now)

    before_ids = {ep.id for ep in store.episodes()}
    stats = apply_plan(store, plan, new_rules, now + 1)
    after_ids = {ep.id for ep in store.episodes()}
    lost = before_ids - after_ids - {
        merged for ep in store.episodes() for merged in ep.context.get("merged_episode_ids", [])
    }

    print(f"episodes_before={len(before_ids)} episodes_after={len(after_ids)}")
    print(f"migrated={stats.migrated} merged={stats.merged} unmapped={stats.unmapped}")
    if stats.unmapped_episode_ids:
        print(f"unmapped_episode_ids={stats.unmapped_episode_ids}")
    if lost:
        print(f"ERROR LOST_EPISODES: {sorted(lost)}")
        violations.append(True)

    if violations:
        print("RESULT: FAIL")
        return 1
    print("RESULT: OK (zero erroneous merges, zero lost episodes)")
    return 0


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m alert_migrator.validator PLAN.json", file=sys.stderr)
        return 2
    with open(argv[1], "r", encoding="utf-8") as fh:
        plan_doc = json.load(fh)
    return run(plan_doc)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
