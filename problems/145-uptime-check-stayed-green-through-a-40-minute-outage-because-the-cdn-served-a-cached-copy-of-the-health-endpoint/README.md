# 145 · Uptime check stayed green through a 40-minute outage because the CDN served a cached copy of the health endpoint

## Problem
An online shop is served through a CDN. To cut origin load, someone added a
CDN rule "cache everything for 1 hour", which also matched `/health`. The
external uptime checker requested `https://shop.example/health` through the
CDN once a minute and alerted on anything but a 200.

When the origin's app servers failed, the CDN kept answering 200 from the
copy it had stored before the outage. Customers got 503s on every real page
for 40 minutes, but the status page and the on-call pager stayed green;
the outage was reported by customers on social media. In the test
simulation (one check a minute, origin down for 40 minutes) the old check
reports **40 out of 40** outage checks as "up", and the cached responses
carry `Age: 1200` and more, the evidence nobody looked at.

## Root cause
Two things together:
- The health response was **cacheable**. The origin sent no
  `Cache-Control`, so the CDN's default rule applied to it.
- The checker **trusted any 200**. It never asked "did this answer come
  from the origin, just now?". Many CDNs ignore a client's
  `Cache-Control: no-cache`, so a request header alone would not have
  helped either.

## Solution
- **App side**: health responses carry `Cache-Control: no-store` so no
  cache keeps them, and echo the `nonce` query parameter in
  `X-Health-Nonce`.
- **Checker side** (`verified_check`): every check sends a new random nonce
  in the query string (a new cache key) plus `Cache-Control: no-cache`, and
  counts the site as up only if the response
  1. is a 200,
  2. echoes exactly that nonce (a stored copy cannot know it),
  3. has no `Age` above 0 (caches add `Age`), and
  4. has a `Date` no older than 30 seconds.

In the simulation the verified check reports **0** of the 40 outage checks
as up. It also fails closed against the old, unfixed app (no nonce echo)
and against a CDN configured to ignore the query string in its cache key:
the nonce check catches both.

## Trade-offs
- Every check now reaches the origin, by design. At one check a minute from
  a few locations this is negligible, but do not point high-frequency load
  tests at the same endpoint.
- The check proves the path CDN → origin works, not that the CDN serves
  real pages well. Keep a second check on a real, cacheable page to catch
  CDN-side problems (bad certificates, misrouted origins).
- An alternative is to bypass the CDN and check the origin directly. That
  is simpler but misses CDN failures; checking both shows which layer broke.
- A `Date` check needs reasonably synced clocks on origin and checker; the
  30-second allowance covers normal NTP drift.

## Run
```bash
python -m unittest -v test_solution.py
```
