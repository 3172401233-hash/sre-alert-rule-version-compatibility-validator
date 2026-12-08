import random

from alert_migrator.notify import NotificationMachine, NotifyEvent


def ev(i, ep, kind, t, seq=0):
    return NotifyEvent(event_id=f"e{i}", episode_id=ep, kind=kind, event_time=t, seq=seq)


def reference_state(events):
    """Final state when events are applied in strict event-time order."""
    transitions = {
        "FIRE": "FIRING",
        "ACK": "ACKED",
        "RESOLVE": "RESOLVED",
        "SILENCE": "SILENCED",
        "UNSILENCE": "FIRING",
    }
    latest = max(events, key=lambda e: (e.event_time, e.seq))
    return transitions[latest.kind]


def test_out_of_order_backfill_never_reverts_state():
    m = NotificationMachine()
    assert m.apply(ev(1, "ep1", "FIRE", 100))
    assert m.apply(ev(2, "ep1", "RESOLVE", 200))
    assert m.state_of("ep1") == "RESOLVED"
    assert not m.apply(ev(3, "ep1", "FIRE", 150))
    assert m.state_of("ep1") == "RESOLVED"
    assert m.stale == 1


def test_duplicate_event_ids_are_idempotent():
    m = NotificationMachine()
    e = ev(1, "ep1", "FIRE", 100)
    assert m.apply(e)
    assert not m.apply(e)
    assert m.duplicates == 1
    assert m.state_of("ep1") == "FIRING"


def test_shuffled_backfill_converges_to_event_time_order():
    rng = random.Random(42)
    kinds = ["FIRE", "ACK", "RESOLVE", "SILENCE", "UNSILENCE"]
    for trial in range(50):
        n = rng.randint(2, 30)
        events = [ev(i, "ep", rng.choice(kinds), t=float(i)) for i in range(n)]
        shuffled = list(events)
        rng.shuffle(shuffled)
        m = NotificationMachine()
        for e in shuffled:
            m.apply(e)
        assert m.state_of("ep") == reference_state(events), f"trial {trial}"
        assert m.applied + m.stale == n


def test_state_never_flaps_during_backfill():
    """Each episode's state changes at most once per applied event, and stale
    events cause zero transitions (no back-and-forth during backfill)."""
    m = NotificationMachine()
    events = [
        ev(1, "ep", "FIRE", 300),
        ev(2, "ep", "RESOLVE", 100),
        ev(3, "ep", "FIRE", 200),
        ev(4, "ep", "ACK", 400),
        ev(5, "ep", "FIRE", 50),
    ]
    transitions = sum(1 for e in events if m.apply(e))
    assert transitions == 2
    assert m.state_of("ep") == "ACKED"
    assert m.stale == 3


def test_correctness_holds_when_dedup_cache_overflows():
    m = NotificationMachine(dedup_capacity=4)
    for i in range(20):
        m.apply(ev(i, "ep", "FIRE", t=float(i)))
    first = ev(100, "ep", "FIRE", t=0.0)
    assert not m.apply(first)
    assert m.state_of("ep") == "FIRING"
    assert m.watermark_of("ep") == (19.0, 0)
