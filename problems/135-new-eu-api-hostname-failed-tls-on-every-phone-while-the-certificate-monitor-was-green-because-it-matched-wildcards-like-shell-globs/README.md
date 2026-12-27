# 135 · New EU API hostname failed TLS on every phone while the certificate monitor was green, because it matched wildcards like shell globs

## Problem
An online shop opened an EU region and published its API there as
`api.eu.shop.example`, served by the same load balancer certificate as everything else:
a wildcard for `*.shop.example`. The certificate monitor, which checks every hostname
we serve for expiry and name coverage, reported all hostnames green. As soon as the
mobile apps switched to the EU endpoint, every request failed with a TLS hostname
error, and EU customers could not log in or check out for two hours until the region
was switched back. The on-call engineer lost time trusting the dashboard.

## Root cause
The monitor decided whether a certificate name covered a hostname with
`fnmatch.fnmatch(hostname, pattern)`. That is shell-glob matching, where `*` matches
any characters, dots included, so `*.shop.example` "matched" `api.eu.shop.example`. TLS
clients follow RFC 6125 instead: a wildcard stands for exactly one whole DNS label, in
the left-most position. `*.shop.example` covers `api.shop.example` but not
`api.eu.shop.example` (two labels) and not `shop.example` (zero labels). The monitor and
every real client disagreed, and only the clients were right. (Python's own
`ssl.match_hostname` was removed in 3.12; certificate checking now happens inside
OpenSSL during the handshake, which is why home-grown monitors write their own.)

## Solution
`name_matches` implements the rules clients use:
- names are compared case-insensitively, ignoring a trailing dot;
- `*` is allowed only as the entire left-most label and matches exactly one non-empty
  label, so the label counts must be equal (this also rejects the bare parent domain);
- partial wildcards (`api*.shop.example`), wildcards in other positions and wildcards
  with fewer than two labels after them (`*.example`) are refused, as browsers do;
- IP addresses are matched only exactly, never by a wildcard.

`uncovered_hostnames` lists the served hostnames the certificate does not cover. In the
test it reports `api.eu.shop.example` where the glob-based monitor reported nothing, and
it returns an empty list once `*.eu.shop.example` is added to the certificate.

## Trade-offs
- The best check is a real handshake: connect to each hostname with
  `ssl.create_default_context()` and let OpenSSL verify it. That also catches missing
  intermediates and wrong certificates on one node (see problems 044 and 092), but needs
  network access to every endpoint. Rule-based matching suits checking certificate
  inventories and planned DNS changes before they go live.
- The minimum-labels rule is a simplification of the Public Suffix List: it refuses
  `*.example` but would accept `*.co.uk`. Clients use the full list.
- Internationalised names must be compared in their ASCII (`xn--`) form; this code
  assumes hostnames are already converted.
- Wildcard certificates spread the impact of a leaked key across every subdomain;
  per-service certificates from an ACME issuer avoid both that and this matching trap.

## Run
```bash
python -m unittest -v test_solution.py
```
