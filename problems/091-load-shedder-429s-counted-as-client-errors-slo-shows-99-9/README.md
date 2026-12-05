# 091 · A third of checkouts were rejected for an hour, but the availability SLO dashboard read 99.84%

## Problem
The checkout API has an availability SLO of 99.9%, measured from the
gateway's access logs. The SLI followed a common rule: 5xx responses are
bad, 2xx/3xx are good, and every 4xx is "the client's fault" and is left out
of the count of valid requests.

During a flash sale the service ran out of capacity. Its load shedder did
its job and rejected excess work with `429 Too Many Requests`, and the edge
proxy logged `499` for customers who closed the page after waiting more than
10 seconds. In the simulated hour in `solution.py` (120,000 checkout
requests) **39,720 requests, 33.1%, failed** from the customer's point of
view, yet the dashboard showed **99.84%** availability, the burn-rate alert
stayed silent, and the incident was found through social media and a drop
in revenue rather than by on-call.

## Root cause
**"4xx means client error" is a convention about status codes, not about
who caused the failure.** `429` is also the code a server sends when *it*
is overloaded, and `499` (an nginx convention, "client closed request") is
logged when the customer gives up, often because the server was too slow.
Classifying by status class alone moved exactly the failures an overload
produces out of the denominator, so the worse the overload, the more traffic
silently left the SLI.

## Solution
`caused_by_verdict` decides by **who caused the response**:

1. The gateway adds a `source` field to every access-log line naming the
   component that produced the response (`app`, `load_shedder`,
   `client_rate_limit`, `edge`).
2. Anything from the `load_shedder` is **bad**, whatever status it used: we
   refused work we were supposed to serve.
3. A `429` from a **per-client quota** (`client_rate_limit`) stays
   excluded: that client went over its own limit, by design. A `429` with
   any other source is treated as ours, because undercounting failures is
   the dangerous direction.
4. A `499` is **bad** when the request had been waiting at least 5 s
   (`SLOW_ENOUGH_TO_BLAME_US_MS`), and excluded when the customer left
   sooner.
5. Real client errors (400, 401, 404, 422) stay excluded, and 5xx stay bad.

For the simulated overload hour:

| Rule | Good | Bad | Excluded | Availability |
|---|---|---|---|---|
| every 4xx excluded (`naive_verdict`) | 76,080 | 120 | 43,800 | 99.84% |
| by cause (`caused_by_verdict`) | 76,080 | 39,720 | 4,200 | 65.70% |

On a healthy hour with only real client errors both rules give the same
number, so the fix changes nothing until the service is in trouble.

## Trade-offs
- It needs the producing component in the logs. If the shedder cannot tag
  its responses, give it a dedicated status or header (for example
  `503` with `Retry-After`, or a `X-Shed: 1` header) so the SLI can tell.
- The 5-second cut-off for `499` is a judgement call; set it near your
  latency SLO threshold. A latency SLI (problem 070) catches slow requests
  more directly; the 499 rule only covers people who gave up before any
  response was logged.
- Treating unknown 429s as bad can over-count if an upstream API rate-limits
  us for our own misbehaviour; that is still a failure the customer saw.
- Excluding client errors at all is a choice. Some teams count them as good
  instead, which keeps the denominator stable; a sudden spike in 4xx (a bad
  client release, a broken form) needs its own alert either way.
- Related: problem 060 (health-check traffic diluting the same SLI) and
  problem 002 (burn-rate alerting on top of it).

## Run
```bash
python -m unittest -v test_solution.py
```
