# 126 · Card terminals rejected the renewed certificate as "not yet valid" because it was deployed the second it was issued

## Problem
A retail chain's card terminals connect over TLS to a payment gateway. The gateway's server
certificate comes from an internal CA and is renewed automatically: a job requests a new
certificate and installs it on the gateway as soon as it arrives.

One renewal happened at 11:02 on a Saturday. Within seconds most terminals in the stores
failed every card payment with "certificate not yet valid". Cash still worked, queues grew,
and some customers left their shopping. Terminals started working again one by one over the
next ten minutes, before anyone had found the cause, which made the incident hard to explain
afterwards.

## Root cause
A certificate is valid from its `notBefore` time, and each **client checks this against its
own clock**. The CA set `notBefore` to the exact second of issuance, and the job deployed the
certificate in that same second.

The terminals synchronise their clocks once a day, and their clocks drift by up to 10 minutes,
mostly slow. To a terminal whose clock is five minutes behind, a certificate that becomes valid
"now" becomes valid five minutes in the future. The gateway's own validity check passed,
because the gateway's clock was correct.

In the simulation (2,000 terminals, clock offsets between 10 minutes slow and 2 minutes fast)
1,675 terminals reject the certificate at the moment it goes live. They recovered in turn as
their clocks reached `notBefore`, which explains the slow, confusing recovery.

## Solution
- **Backdate `notBefore`** by `BACKDATE_SECONDS` (one hour, more than the maximum skew) when
  issuing, keeping the expiry date the same. With this, all 2,000 simulated terminals accept
  the certificate as soon as it is deployed. Public CAs backdate for the same reason; Let's
  Encrypt, for example, sets `notBefore` one hour in the past.
- **Gate the deploy** on what the slowest client sees: `ready_to_deploy` waits until
  `notBefore + MAX_CLIENT_CLOCK_SKEW_SECONDS`, so a certificate from a CA that does not
  backdate is held back for up to ten minutes instead of breaking terminals.
- The gate also refuses a certificate with less than `MIN_REMAINING_SECONDS` (7 days) of life
  left, counting the skew margin at the expiry end, where fast clocks fail first.

## Trade-offs
- Backdating makes a certificate valid for a short time before it existed. That is harmless
  for server certificates; it matters only if you rely on `notBefore` as an issuance time in
  audits.
- The skew limit must come from measurement. Collect client clock offsets (many TLS or HTTP
  clients send a timestamp, or compare request `Date` headers) and alert when devices drift
  beyond the limit; the real fix for devices is reliable NTP.
- Waiting in the gate delays every renewal by the skew window; with renewal at two-thirds of
  the lifetime this costs nothing in practice.
- The same problem hits signed tokens (JWT `nbf` / `iat`) and signed URLs; validators usually
  allow a leeway of a few minutes for this reason.

## Run
```bash
python -m unittest -v test_solution.py
```
