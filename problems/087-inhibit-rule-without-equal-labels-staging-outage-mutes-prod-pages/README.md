# 087 · A production checkout outage never paged because the staging cluster was switched off

## Problem
A platform team runs several Kubernetes clusters (`prod-eu`, `prod-us`,
`stg-1`, ...) monitored by one Prometheus/Alertmanager setup. When a whole
cluster drops off the network, dozens of alerts fire at once (pods, nodes,
endpoints). To cut that noise, someone added an inhibition rule: while
`ClusterUnreachable` fires, suppress all other `warning` and `critical`
alerts.

One evening the staging cluster was powered off for planned maintenance.
Ten minutes later a bad config push broke checkout in production. The
`CheckoutErrorRate` alert fired in Prometheus, but no one was paged; the
incident was found 30 minutes later through customer complaints. The
Alertmanager UI showed the alert as "inhibited".

In the simulation (staging off for minutes 0-45, production incident in
minutes 10-40), the original rule pages for **0 of the 30 minutes** of the
production incident. Only `ClusterUnreachable{cluster="stg-1"}` itself
notified anyone.

## Root cause
An inhibition rule mutes a target alert while **any** firing alert matches
the source matchers, unless the `equal` list says which labels must be the
same on both. The rule had no `equal: [cluster]`, so "staging is
unreachable" muted every warning and critical alert in every cluster.

Two details make this worse:
- Inhibited alerts do not notify and are easy to miss; unlike a silence
  (problem 030), no person created anything at the time.
- Alertmanager treats an `equal` label that is **missing on both** alerts
  as equal, so even a scoped rule mutes unlabelled targets when the source
  alert has no `cluster` label (for example, a global blackbox probe).

## Solution
`solution.py` evaluates inhibition with Alertmanager's semantics
(`matches`, `same_scope`, `is_inhibited`, and an alert never inhibits
itself) and fixes the problem in two places:

1. `FIXED_RULE` adds `equal=("cluster",)`, so `ClusterUnreachable` only
   mutes alerts from the same cluster. Staging's crash-loop noise is still
   muted; production pages for **all 30 minutes**.
2. `lint_inhibit_rule` rejects rules with no `equal` labels, and, given the
   currently firing alerts, reports source alerts missing an `equal`
   label. Run it in CI on the Alertmanager config and as a periodic check.

## Trade-offs
- Scoping by `cluster` assumes every alert carries a correct `cluster`
  label. Add it centrally (Prometheus `external_labels` or relabelling)
  rather than trusting each rule author.
- Some rules are meant to be global (for example, "monitoring pipeline
  down" muting "no data" alerts everywhere). Allow them explicitly with a
  documented exception instead of dropping the lint.
- Inhibition hides alerts by design. Show inhibited alerts on the
  dashboard and alert on unusually long inhibition, so a wrong rule is
  visible before an incident.
- The model supports only equality matchers; real Alertmanager also has
  regex and negative matchers, which make over-broad rules even easier.

## Run
```bash
python -m unittest -v test_solution.py
```
