# 119 · Every call to the payment provider sent eight DNS queries because ndots:5 tried cluster search domains first

## Problem
A checkout service on Kubernetes calls an external payment provider at
`api.payments.example.com` for every order. During a sales peak, checkout latency jumped and
some payments failed with "temporary failure in name resolution". The cluster DNS pods
(CoreDNS) were at full CPU, and their logs were full of `NXDOMAIN` answers for strange names
like `api.payments.example.com.shop.svc.cluster.local`.

In the tests, one lookup of the provider's name sends **8** DNS queries, and only the last
two (A and AAAA for the real name) are useful. The lookup takes 4 sequential round trips
instead of 1.

## Root cause
Kubernetes writes this into every pod's `/etc/resolv.conf`:

```
search shop.svc.cluster.local svc.cluster.local cluster.local
options ndots:5
```

The resolver rule is: a name with **fewer than `ndots` dots** is treated as possibly
relative, so every search domain is appended and tried first, and the bare name is tried
last. `api.payments.example.com` has 3 dots, fewer than 5, so it is tried as
`...shop.svc.cluster.local`, `...svc.cluster.local` and `...cluster.local` (all `NXDOMAIN`)
before the real name. glibc asks for A and AAAA records for each candidate, so that is
4 × 2 = 8 queries. Every external call paid this, so DNS load was four times what it needed to
be and grew with traffic.

`ndots:5` exists so that names like `orders.shop.svc` still find in-cluster services; it is a
safe default for short names and an expensive one for external names.

## Solution
Two fixes, either of which brings the lookup down to 2 queries:

- **Use an absolute name with a trailing dot** (`api.payments.example.com.`) in the
  service's configuration. A trailing dot tells the resolver the name is complete, so no
  search domain is tried. Watch out: TLS certificate checks and HTTP `Host` headers usually
  want the name without the dot, so set it only where the client library strips it.
- **Lower `ndots` for the pod** with `dnsConfig: {options: [{name: ndots, value: "2"}]}`.
  Names with 2 or more dots are then tried as-is first. Short in-cluster names (`orders`,
  `orders.shop`) have fewer dots and still go through the search list, so they keep working
  (the tests check both).

## Trade-offs
- With `ndots:2`, a two-label external name such as `example.com` still pays 8 queries, and a
  three-label in-cluster name like `orders.shop.svc` is now tried on the public internet
  first. Pick the value that matches the names the service actually uses, or use full names.
- A node-local DNS cache (NodeLocal DNSCache) absorbs the repeated `NXDOMAIN` answers and
  reduces latency, but the queries are still made; it treats the symptom.
- The count assumes glibc's A + AAAA behaviour; other resolvers (for example musl in Alpine
  images) differ in details, so measure with the base image you actually ship.
- Application-level DNS caching (or connection reuse with keep-alive) cuts lookups too, but
  has to respect TTLs or it breaks failover (see problem 009).

## Run
```bash
python -m unittest -v test_solution.py
```
