from alert_migrator.rules import AlertRule, normalize_expr


def make_rule(**kw):
    base = dict(name="HighCPU", expr="avg(cpu) > 0.9", severity="critical")
    base.update(kw)
    return AlertRule(**base)


def test_fingerprint_ignores_name_and_version():
    a = make_rule(name="HighCPU", version="v1")
    b = make_rule(name="HighCPURenamed", version="v9")
    assert a.fingerprint() == b.fingerprint()


def test_fingerprint_changes_with_semantics():
    base = make_rule()
    assert base.fingerprint() != make_rule(expr="avg(cpu) > 0.8").fingerprint()
    assert base.fingerprint() != make_rule(severity="warning").fingerprint()
    assert base.fingerprint() != make_rule(labels={"team": "sre"}).fingerprint()
    assert base.fingerprint() != make_rule(for_seconds=60).fingerprint()


def test_expr_whitespace_normalized():
    a = make_rule(expr="avg(cpu)   >   0.9")
    b = make_rule(expr="avg(cpu) > 0.9\n")
    assert a.fingerprint() == b.fingerprint()
    assert normalize_expr("  a   b\n") == "a b"


def test_label_order_irrelevant():
    a = make_rule(labels={"a": "1", "b": "2"})
    b = make_rule(labels={"b": "2", "a": "1"})
    assert a.fingerprint() == b.fingerprint()
