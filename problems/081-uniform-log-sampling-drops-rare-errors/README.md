# 081 · Payment timeouts during an incident left no trace in the logs after "1% log sampling" was switched on

## Problem
To halve the log bill, the platform team configured the log shipper on the
checkout service to keep a random **1%** of lines. A month later customers
reported failed payments over one hour. The on-call engineer searched the
logs for `payment provider timeout` and found nothing, so the team spent the
night suspecting the frontend. The provider's own status page later
confirmed timeouts on their side. The errors had been logged, then dropped
by the shipper.

## Root cause
Uniform sampling gives **every line the same 1% chance**. That works for
100,000 near-identical `GET /cart/... 200` lines, but the incident had only
**6** error lines, and the chance that all six are dropped is
`0.99^6 ≈ 94%`. In the reproduction (100,000 INFO lines plus 6 errors in an
hour) `naive_sample` drops all six errors in **189 of 200** seeded runs.
Sampling is meant to cut *repetition*, but this setup cut *rarity* just as
hard, and rare lines are usually the interesting ones.

## Solution
`PrioritySampler` decides per line:
1. `WARNING`, `ERROR` and `CRITICAL` are **always kept** (any letter case).
2. Each message is reduced to a **template** (`message_template` replaces
   numbers, hex ids and quoted values with `<v>`). The first
   `FIRST_SEEN_PER_WINDOW` (5) lines of each template in every 60 s window
   are kept, so a new kind of INFO line is never invisible.
3. Only the remaining repetitive lines are sampled at 1%, and each kept line
   carries its `sample_rate` so `estimated_count` can scale counts back up
   (each kept line counts as `1 / sample_rate` lines).

In the reproduction it keeps **1,311 of 100,006** lines (1.3%), all 6 errors
among them, and estimates the cart requests as **100,800** (true: 100,000).

## Trade-offs
- An error flood (a dependency down, 10,000 errors a minute) is kept in full.
  Combine this with a per-template rate limit on errors
  (see problem 018, per-callsite log limits) to cap that case.
- Templates come from a regex. Messages with variable words (user names,
  free text) make many templates and keep more lines than intended; a
  logger that passes a fixed format string with separate arguments is more
  reliable.
- Per-line random sampling splits one request's lines. Sampling by trace or
  request id (keep all or none of a request) gives complete stories at the
  same volume.
- Metrics, not logs, should drive alerts. Sampled logs are for
  investigation, and the estimates are only approximate.

## Run
```bash
python -m unittest -v test_solution.py
```
