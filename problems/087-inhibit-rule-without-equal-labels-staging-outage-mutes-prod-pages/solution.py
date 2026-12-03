"""Alert inhibition that muted production because staging was down.

To cut noise during cluster outages, the on-call team added an inhibition
rule: while ``ClusterUnreachable`` fires, suppress every other warning and
critical alert. The rule had no ``equal: [cluster]``, so it did not say
"in the same cluster". When the staging cluster was powered off for
maintenance, its ClusterUnreachable alert silently muted a real checkout
outage in production for half an hour.

This module evaluates inhibition the way Alertmanager does (including its
rule that a label missing on both alerts counts as equal) and adds
``lint_inhibit_rule``, which rejects rules without ``equal`` labels and
reports firing source alerts that lack them.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Alert:
    name: str
    labels: dict[str, str] = field(default_factory=dict)

    def label(self, key: str) -> str | None:
        """Value of a label; 'alertname' is a label too, as in Prometheus."""
        if key == "alertname":
            return self.name
        return self.labels.get(key)


@dataclass(frozen=True)
class InhibitRule:
    """Mute alerts matching target_match while one matching source_match fires."""

    source_match: dict[str, tuple[str, ...]]
    target_match: dict[str, tuple[str, ...]]
    equal: tuple[str, ...] = ()


def matches(alert: Alert, matchers: dict[str, tuple[str, ...]]) -> bool:
    """True if every matcher's label has one of the allowed values."""
    for key, allowed_values in matchers.items():
        if alert.label(key) not in allowed_values:
            return False
    return True


def same_scope(source: Alert, target: Alert, equal: tuple[str, ...]) -> bool:
    """Alertmanager semantics: each 'equal' label must match; missing on both counts."""
    for key in equal:
        if source.label(key) != target.label(key):
            return False
    return True


def is_inhibited(target: Alert, firing: list[Alert], rule: InhibitRule) -> bool:
    """True if some other firing alert inhibits ``target`` under ``rule``."""
    if not matches(target, rule.target_match):
        return False
    for source in firing:
        # An alert never inhibits itself, even if it matches both sides.
        if source is target:
            continue
        if matches(source, rule.source_match) and same_scope(source, target, rule.equal):
            return True
    return False


def alerts_to_notify(firing: list[Alert], rules: list[InhibitRule]) -> list[Alert]:
    """The alerts that still page after inhibition."""
    notify = []
    for alert in firing:
        if not any(is_inhibited(alert, firing, rule) for rule in rules):
            notify.append(alert)
    return notify


def lint_inhibit_rule(rule: InhibitRule, firing: list[Alert] | None = None) -> list[str]:
    """Problems that make a rule mute alerts outside the failing scope."""
    problems = []
    if not rule.equal:
        problems.append("rule has no 'equal' labels, so one source alert mutes "
                        "matching alerts in every cluster, region and environment")
    # A source alert missing an 'equal' label is "equal" to every target that
    # also lacks it, e.g. global probes with no cluster label.
    for alert in firing or []:
        if not matches(alert, rule.source_match):
            continue
        for key in rule.equal:
            if alert.label(key) is None:
                problems.append(f"source alert {alert.name} has no '{key}' label")
    return problems


SEVERITIES_TO_MUTE = ("warning", "critical")

# The rule as it was deployed.
ORIGINAL_RULE = InhibitRule(
    source_match={"alertname": ("ClusterUnreachable",)},
    target_match={"severity": SEVERITIES_TO_MUTE},
)

# The same rule, scoped to the cluster that is actually unreachable.
FIXED_RULE = InhibitRule(
    source_match={"alertname": ("ClusterUnreachable",)},
    target_match={"severity": SEVERITIES_TO_MUTE},
    equal=("cluster",),
)
