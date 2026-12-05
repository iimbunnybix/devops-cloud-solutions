# 092 · Customers hit certificate errors on one connection in four while the expiry monitor said 61 days left

## Problem
`shop.example.com` is served by four load-balancer nodes behind DNS
round-robin (four A records) plus one AAAA record. Certificates are renewed
automatically and pushed to each node. One node was out of rotation during
the last renewal and came back with the **old certificate, 2 days from
expiry**.

The expiry monitor (an hourly job like the one in problem 005) resolved the
hostname with
`socket.gethostbyname`, which returns a single IPv4 address, connected to
it and reported that certificate's days left. DNS rotates its record order,
so in `solution.py`'s simulation four checks in a row read **61, 61, 61 and
2 days**: three out of four checks said all was well. The AAAA address was
never checked at all, and it was refusing connections, so IPv6 users could
not reach the shop. Two days later the old certificate expired and about a
quarter of IPv4 connections failed with browser certificate warnings, while
the dashboard still mostly showed 59 days.

## Root cause
**A hostname is not an endpoint.** The certificate a user gets depends on
which address they connect to, and with round-robin DNS, anycast or several
load-balancer nodes that can differ per address. Checking "the" certificate
of a hostname checks one sample of the fleet, chosen by DNS order, and an
IPv4-only lookup ignores IPv6 users entirely.

## Solution
`check_all_endpoints`:

1. Resolves **every** address, IPv4 and IPv6 (`getaddrinfo` in
   `system_resolver_addresses`, instead of `gethostbyname`), and removes
   duplicates.
2. Connects to each address separately, sending the hostname as **SNI**.
   Without SNI a node may return its default certificate, which can be valid
   for months while the real one expires.
3. Reports days left **per endpoint**; `worst_days_left` gives the number to
   graph and `needs_alert` pages when any endpoint has fewer than 14 days
   left.
4. Treats an address it cannot connect to as a failure and pages, because
   users DNS sends there fail too. A hostname that resolves to nothing also
   pages.

For the simulated fleet the fixed monitor reports 61 days on three nodes,
**2 days** on the stale node, `ConnectionRefusedError` on the IPv6 address,
and pages on every run.

## Trade-offs
- The monitor sees the addresses that *its* resolver returns. GeoDNS or
  anycast can send other regions elsewhere; run probes from several
  locations or check the node inventory directly (the load balancer's API)
  instead of DNS.
- Node-level checks are more connections: one per address per run, which is
  still tiny compared to real traffic.
- Days left is computed against the leaf certificate only. A node can serve
  a fresh leaf with a missing or expired intermediate; problem 044 covers
  checking the full chain.
- The better long-term fix is in the renewal pipeline: verify each node
  after pushing a new certificate and keep an out-of-rotation node from
  rejoining until it has the current one.

## Run
```bash
python -m unittest -v test_solution.py
```
