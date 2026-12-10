# 102 · On-call acknowledged a warning at 2 a.m., and nobody was paged again as it became a three-hour outage

## Problem
A payments platform pages its on-call engineer through an in-house paging
service. At 02:00 an alert fired for a rising error rate on the card
authorization API (warning, about 5% errors). The engineer acknowledged it
from bed at 02:04, meaning to look in a minute, and fell back asleep. At
02:40 the error rate passed 60% and the alert became critical. Nobody was
paged. The secondary on-call was never contacted. A merchant's support team
called in at 05:00, and the incident was resolved at 05:10: three and a half
hours of failed card payments, most of them after the alert went critical.

In the simulation of that night (evaluated every minute), the original
paging logic sent **one page** for the whole incident.

## Root cause
The paging service treated an acknowledgement as "someone is handling this
until it resolves". An ack never expired, did not record which severity was
acknowledged, and stopped escalation entirely. So one tap on a phone at
02:04 silenced every later signal: the jump to critical, the hours with no
progress, and the escalation to the secondary that exists for exactly the
case where the primary cannot act.

## Solution
`Incident` in `solution.py` keeps the trigger page and adds three rules:

1. **Acks expire** after 30 minutes. If the alert is still firing, the
   primary is paged again ("acknowledgement expired"). An engineer who is
   working on it renews the ack, which costs one tap.
2. **An ack covers one severity.** If the incident gets worse than what was
   acknowledged (warning to critical), the ack is dropped and the primary is
   paged at once.
3. **Silence escalates.** A page not acknowledged within 15 minutes goes to
   the secondary.

Replaying the night with the same single ack at 02:04, the fixed logic
pages the primary at 02:00 and 02:34 and the secondary at 02:49, instead of
leaving the outage unseen until 05:00. A test also shows that an engineer
who keeps renewing the ack gets only the trigger page and the 02:40
"severity rose to critical" page.

## Trade-offs
- Expiring acks add pages during long incidents where someone really is
  working. Renewing is cheap, and the alternative (a silent incident) is
  worse; teams can also set a longer timeout once an incident has a named
  commander.
- Breaking the ack on rising severity depends on severities being
  meaningful; noisy severity flapping (problem 089) would cause repeat pages.
- Commercial tools (PagerDuty, Opsgenie, Grafana OnCall) support ack
  timeouts and escalation policies, but they are often left at defaults
  where acks never expire. Check the settings rather than assuming.
- Escalating once and then waiting still needs a final step: after the
  secondary, page the incident manager or a team channel.

## Run
```bash
python -m unittest -v test_solution.py
```
