from alert_migrator.episodes import EpisodeStore
from alert_migrator.rules import AlertRule


def test_same_name_different_semantics_never_merge():
    store = EpisodeStore()
    old = AlertRule(name="HighCPU", expr="avg(cpu) > 0.9", version="v1")
    new = AlertRule(name="HighCPU", expr="avg(cpu) > 0.7", version="v2")
    ep_old, _ = store.get_or_create(old, {"host": "h1"}, now=1.0)
    ep_new, _ = store.get_or_create(new, {"host": "h1"}, now=2.0)
    assert ep_old.id != ep_new.id
    assert len(store) == 2


def test_same_semantics_rename_reuses_episode():
    store = EpisodeStore()
    old = AlertRule(name="HighCPU", expr="avg(cpu) > 0.9", version="v1")
    renamed = AlertRule(name="CPUOnFire", expr="avg(cpu) > 0.9", version="v2")
    ep1, created1 = store.get_or_create(old, {"host": "h1"}, now=1.0)
    ep2, created2 = store.get_or_create(renamed, {"host": "h1"}, now=2.0)
    assert created1 and not created2
    assert ep1.id == ep2.id
    assert len(store) == 1


def test_distinct_groups_distinct_episodes():
    store = EpisodeStore()
    rule = AlertRule(name="HighCPU", expr="avg(cpu) > 0.9")
    store.get_or_create(rule, {"host": "h1"}, now=1.0)
    store.get_or_create(rule, {"host": "h2"}, now=1.0)
    assert len(store) == 2
