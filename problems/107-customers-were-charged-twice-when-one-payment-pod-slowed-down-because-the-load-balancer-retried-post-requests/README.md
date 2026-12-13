# 107 · Customers were charged twice when one payment pod slowed down, because the load balancer retried POST requests

## Problem
An online retailer's payment service runs as three pods behind a reverse
proxy. To ride out pod crashes, the platform team had configured the proxy to
"retry on the next upstream" after an error **or a timeout** (in nginx terms,
`proxy_next_upstream error timeout` together with `non_idempotent`; similar
knobs exist in Envoy, HAProxy and cloud load balancers), with a 3-second
upstream timeout.

One evening a pod started stalling on garbage collection pauses. Checkout
kept working and dashboards showed 100% success, but the next morning
support had a queue of customers charged twice, and finance had to refund
them and pay chargeback fees on the ones who disputed.

In the simulation (1,000 `POST /charges`, one of three pods slow on 30% of
requests) the original configuration returns **200 for all 1,000** requests
and charges **105 customers twice**.

## Root cause
**A timeout does not mean the request was not processed.** The slow pod
received the charge, called the card network, and only replied after the
proxy had stopped waiting. The proxy then re-sent the same POST to a healthy
pod, which charged the card again. Retrying after the request has reached a
backend is only safe for idempotent methods; POST (and PATCH) are not. The
"100% success" on the dashboard was the retry hiding the first attempt.

## Solution
`safe_should_retry` distinguishes *where* the failure happened:

- **Connection refused / reset before sending** (`CONNECT_ERROR`): the pod
  never saw the request, so it is retried on another pod for every method.
  A pod that is down still causes no client errors.
- **Timeout or 5xx after sending**: retried only for idempotent methods
  (`GET`, `HEAD`, `OPTIONS`, `PUT`, `DELETE`). A POST gets a `504` instead.

With the same traffic there are **0 duplicate charges**; **96** customers get
a `504` for a charge that went through once. The checkout client must then
check the charge status or retry with its idempotency key (backend problem
001), because only the application can tell whether a retry is safe.

## Trade-offs
- Clients now see 504s that a retry used to hide. That is the honest result:
  the payment's outcome is unknown, and only an idempotency key or a status
  lookup can resolve it without risking a second charge.
- If every POST endpoint is made idempotent with keys, the proxy could retry
  POSTs that carry an `Idempotency-Key` header; do that per route, not
  globally.
- Fix the slow pod too: an outlier-ejection or circuit-breaker policy removes
  a pod that keeps timing out, which reduces how many requests hit the
  unknown-outcome case at all.

## Run
```bash
python -m unittest -v test_solution.py
```
