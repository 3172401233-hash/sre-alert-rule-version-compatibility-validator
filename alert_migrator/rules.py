from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Mapping

_WHITESPACE = re.compile(r"\s+")


def normalize_expr(expr: str) -> str:
    return _WHITESPACE.sub(" ", expr.strip())


@dataclass(frozen=True)
class AlertRule:
    """An alert rule. Identity is semantic: `name` and `version` are labels,
    never part of the fingerprint, so a rename cannot merge or split episodes
    and a semantic change can never hide behind an unchanged name."""

    name: str
    expr: str
    severity: str = "warning"
    labels: Mapping[str, str] = field(default_factory=dict)
    annotations: Mapping[str, str] = field(default_factory=dict)
    for_seconds: float = 0.0
    version: str = "v1"

    def semantics(self) -> dict:
        return {
            "expr": normalize_expr(self.expr),
            "severity": self.severity,
            "labels": dict(sorted(self.labels.items())),
            "annotations": dict(sorted(self.annotations.items())),
            "for_seconds": float(self.for_seconds),
        }

    def fingerprint(self) -> str:
        canonical = json.dumps(self.semantics(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
