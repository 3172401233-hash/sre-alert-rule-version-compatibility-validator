import json

from alert_migrator.validator import main, run


def build_doc(with_mapping):
    old = {
        "name": "HighCPU",
        "expr": "avg(cpu) > 0.9",
        "severity": "critical",
        "version": "v1",
    }
    new = {
        "name": "HighCPU",
        "expr": "avg(cpu) > 0.7",
        "severity": "critical",
        "version": "v2",
    }
    from alert_migrator.rules import AlertRule

    old_fp = AlertRule(**old).fingerprint()
    new_fp = AlertRule(**new).fingerprint()
    doc = {
        "old_rules": [old],
        "new_rules": [new],
        "episodes": [{"rule": "HighCPU", "group_labels": {"host": "h1"}}],
        "migrations": [],
        "now": 1000.0,
    }
    if with_mapping:
        doc["migrations"] = [{"source": old_fp, "target": new_fp}]
    return doc


def test_validator_rejects_silent_semantic_change(capsys):
    rc = run(build_doc(with_mapping=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "SILENT_MERGE_RISK" in out


def test_validator_accepts_explicit_mapping(capsys):
    rc = run(build_doc(with_mapping=True))
    out = capsys.readouterr().out
    assert rc == 0
    assert "zero erroneous merges, zero lost episodes" in out
    assert "migrated=1" in out


def test_validator_cli(tmp_path, capsys):
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(build_doc(with_mapping=True)))
    assert main(["validator", str(plan_file)]) == 0
