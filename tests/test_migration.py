from alert_migrator.episodes import EpisodeStatus, EpisodeStore
from alert_migrator.migration import (
    MigrationPlan,
    RuleMigration,
    apply_plan,
    validate_plan,
)
from alert_migrator.rules import AlertRule

OLD = AlertRule(name="HttpErrors", expr="rate(errors[5m]) > 1", version="v1")
NEW_A = AlertRule(
    name="HttpErrors5xx", expr='rate(errors{code=~"5.."}[5m]) > 1', version="v2"
)
NEW_B = AlertRule(
    name="HttpErrors4xx", expr='rate(errors{code=~"4.."}[5m]) > 1', version="v2"
)


def split_plan():
    return MigrationPlan(
        [
            RuleMigration(OLD.fingerprint(), NEW_A.fingerprint(), {"class": "5xx"}),
            RuleMigration(OLD.fingerprint(), NEW_B.fingerprint(), {"class": "4xx"}),
        ]
    )


def test_split_rule_routes_and_preserves_context():
    store = EpisodeStore()
    ep5, _ = store.get_or_create(OLD, {"class": "5xx", "host": "h1"}, now=1.0)
    ep4, _ = store.get_or_create(OLD, {"class": "4xx", "host": "h1"}, now=1.0)
    ep5.context["ticket"] = "INC-1234"

    stats = apply_plan(store, split_plan(), [NEW_A, NEW_B], now=2.0)

    assert stats.migrated == 2 and stats.unmapped == 0
    assert ep5.fingerprint == NEW_A.fingerprint()
    assert ep4.fingerprint == NEW_B.fingerprint()
    assert ep5.context["ticket"] == "INC-1234"
    assert (OLD.version, OLD.fingerprint()) in ep5.lineage
    assert (NEW_A.version, NEW_A.fingerprint()) in ep5.lineage


def test_unmapped_episode_is_retained_not_dropped():
    store = EpisodeStore()
    ep, _ = store.get_or_create(OLD, {"class": "3xx", "host": "h1"}, now=1.0)
    stats = apply_plan(store, split_plan(), [NEW_A, NEW_B], now=2.0)
    assert stats.unmapped == 1
    assert store.get(ep.id) is ep
    assert ep.status == EpisodeStatus.OPEN
    assert ep.fingerprint == OLD.fingerprint()


def test_explicit_merge_of_two_rules():
    old_a = AlertRule(name="CpuA", expr="cpu_a > 1", version="v1")
    old_b = AlertRule(name="CpuB", expr="cpu_b > 1", version="v1")
    merged_rule = AlertRule(name="Cpu", expr="cpu > 1", version="v2")
    store = EpisodeStore()
    ep_a, _ = store.get_or_create(old_a, {"host": "h1"}, now=1.0)
    ep_b, _ = store.get_or_create(old_b, {"host": "h1"}, now=1.0)
    ep_a.context["note"] = "from-a"
    plan = MigrationPlan(
        [
            RuleMigration(old_a.fingerprint(), merged_rule.fingerprint()),
            RuleMigration(old_b.fingerprint(), merged_rule.fingerprint()),
        ]
    )
    stats = apply_plan(store, plan, [merged_rule], now=2.0)
    assert stats.merged == 1
    assert len(store) == 1
    survivor = next(iter(store.episodes()))
    assert ep_a.id in survivor.context["merged_episode_ids"] or ep_b.id in survivor.context["merged_episode_ids"]
    assert "note" in survivor.context
    assert len(survivor.lineage) >= 2


def test_validate_flags_silent_merge_risk():
    new_same_name = AlertRule(name="HttpErrors", expr="rate(errors[5m]) > 5", version="v2")
    violations = validate_plan([OLD], [new_same_name], MigrationPlan([]))
    codes = {v.code for v in violations}
    assert "SILENT_MERGE_RISK" in codes
    assert "ORPHANED_RULE" in codes


def test_validate_flags_unknown_target_and_ambiguous_split():
    plan = MigrationPlan(
        [
            RuleMigration(OLD.fingerprint(), "deadbeef", {}),
            RuleMigration(OLD.fingerprint(), NEW_A.fingerprint(), {"class": "5xx"}),
            RuleMigration(OLD.fingerprint(), NEW_B.fingerprint(), {"class": "5xx"}),
        ]
    )
    violations = validate_plan([OLD], [NEW_A, NEW_B], plan)
    codes = {v.code for v in violations}
    assert "UNKNOWN_TARGET" in codes
    assert "AMBIGUOUS_SPLIT" in codes


def test_validate_clean_plan_passes():
    violations = validate_plan([OLD], [NEW_A, NEW_B], split_plan())
    assert violations == []
