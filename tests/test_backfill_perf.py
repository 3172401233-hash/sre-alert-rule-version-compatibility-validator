import random
import gc
import tracemalloc

from alert_migrator.backfill import BackfillEngine
from alert_migrator.notify import NotificationMachine, NotifyEvent

RECOVERY_BUDGET_SECONDS = 30.0


def make_events(n_episodes, events_per_episode, seed=7, id_prefix=""):
    rng = random.Random(seed)
    kinds = ["FIRE", "ACK", "RESOLVE", "FIRE", "RESOLVE", "SILENCE"]
    events = []
    for ep in range(n_episodes):
        ep_id = f"ep{ep}"
        t = rng.uniform(0, 1_000_000)
        for i in range(events_per_episode):
            events.append(
                NotifyEvent(
                    event_id=f"{id_prefix}{ep}-{i}",
                    episode_id=ep_id,
                    kind=rng.choice(kinds),
                    event_time=t + i,
                )
            )
    rng.shuffle(events)
    return events


def iter_events(n_episodes, events_per_episode, seed=7, id_prefix=""):
    rng = random.Random(seed)
    kinds = ["FIRE", "ACK", "RESOLVE", "FIRE", "RESOLVE", "SILENCE"]
    base_times = [rng.uniform(0, 1_000_000) for _ in range(n_episodes)]
    for i in range(events_per_episode):
        for ep in range(n_episodes):
            yield NotifyEvent(
                event_id=f"{id_prefix}{ep}-{i}",
                episode_id=f"ep{ep}",
                kind=rng.choice(kinds),
                event_time=base_times[ep] + i,
            )


def test_backfill_recovers_within_budget():
    events = make_events(n_episodes=50_000, events_per_episode=12)
    machine = NotificationMachine(dedup_capacity=200_000)
    engine = BackfillEngine(machine)
    stats = engine.process_stream(events)
    recover_seconds = engine.recover()

    total = stats.seconds + recover_seconds
    assert stats.events == 600_000
    assert stats.episodes == 50_000
    assert total < RECOVERY_BUDGET_SECONDS, f"recovery took {total:.1f}s"

    expected = {}
    for e in events:
        cur = expected.get(e.episode_id)
        if cur is None or (e.event_time, e.seq) > (cur.event_time, cur.seq):
            expected[e.episode_id] = e
    transitions = {
        "FIRE": "FIRING",
        "ACK": "ACKED",
        "RESOLVE": "RESOLVED",
        "SILENCE": "SILENCED",
        "UNSILENCE": "FIRING",
    }
    for ep_id in ("ep0", "ep123", "ep49999"):
        assert machine.state_of(ep_id) == transitions[expected[ep_id].kind]


def test_memory_bounded_under_repeated_backfill():
    episodes = 5_000
    per_episode = 6

    machine = NotificationMachine(dedup_capacity=1_024)
    engine = BackfillEngine(machine)

    tracemalloc.start()
    engine.process_stream(iter_events(episodes, per_episode, seed=1))
    engine.process_stream(iter_events(episodes, per_episode, seed=2, id_prefix="r1-"))
    gc.collect()
    current_after_warmup, _ = tracemalloc.get_traced_memory()

    for round_no in range(2, 10):
        engine.process_stream(iter_events(episodes, per_episode, seed=round_no, id_prefix=f"r{round_no}-"))
    gc.collect()
    current_after_replays, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    growth = current_after_replays - current_after_warmup
    assert growth < 4 * 1024 * 1024, f"memory grew by {growth / 1e6:.1f} MiB"
    assert machine.tracked_episodes() == episodes

    for ep in range(0, episodes, 499):
        assert machine.watermark_of(f"ep{ep}") is not None
