# 122 · Flapping alert kept restarting the escalation timer, and the secondary on-call was never paged

## Problem
An online retailer's paging policy is: page the primary on-call, and if nobody
acknowledges within 15 minutes, page the secondary, then the engineering manager
15 minutes later. During a checkout outage the `checkout-5xx` alert flapped:
error rates dipped below the threshold for about a minute, the alert resolved,
and it fired again, every five minutes. The primary's phone had run out of
battery. For an hour the only thing that happened was the primary's dead phone
receiving page after page; the secondary learned about the outage from a
customer-support channel.

In the tests (a 60-minute outage that re-fires every 5 minutes and is resolved
for 1 minute of each period), the original policy sends **13** pages, all to
the primary, and never pages the secondary or the manager.

## Root cause
The escalation timer belonged to each *trigger*, not to the *incident*. Every
re-fire replaced the incident with a new one whose clock started at zero, so the
15-minute deadline could only be reached by an alert that stayed firing for 15
straight minutes. A flapping alert, which is common in exactly the partial
outages where a human is most needed, reset the clock before it ever expired.

## Solution
`Escalator` keeps one incident per dedup key (`checkout-5xx`):
- The escalation clock is anchored to the incident's first trigger
  (`first_trigger_at`); a re-fire marks it firing again and keeps both the clock
  and the level already paged.
- A re-fire within 10 minutes of a resolve (`REOPEN_WINDOW_SECONDS`) is the same
  incident; after that it is a new one.
- Escalation pauses while the alert is resolved, and on re-fire catches up to
  the level that is due.
- Only an acknowledgement stops escalation.

With the same replay it pages the primary at minute 0, the secondary at minute
15 and the manager at minute 30, each exactly once.

## Trade-offs
- A long reopen window can merge two unrelated problems with the same alert
  name into one incident, and later escalate the second one sooner than
  expected. Ten minutes is a judgement call; tune it per alert.
- Pausing escalation while resolved means an alert that stays resolved most of
  the time escalates on its next re-fire rather than during the gap. Some teams
  prefer to keep escalating until a human acknowledges or the incident is
  closed for good; that is stricter and noisier.
- Fixing the alert itself (hysteresis, a `for:` duration, or a longer
  evaluation window) reduces the flapping, but the escalation policy should not
  depend on alerts being well-behaved.
- Hosted paging tools already group by dedup key; this models the rule they
  implement so it can be tested against your own routing code.

## Run
```bash
python -m unittest -v test_solution.py
```
