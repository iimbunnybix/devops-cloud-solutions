# 080 · New sidecar's pods stuck in ContainerCreating: "memory: 512m" passed the linter but meant half a byte

## Problem
A platform team added a log-shipping sidecar to every service's Helm chart,
with `resources.limits.memory: 512m`. The in-house pre-deploy linter, which
checks that no container asks for more than 2 GiB, reported
"sidecar: 512 MiB, OK". After the chart rolled out, new pods across 30
services sat in `ContainerCreating` with runtime errors about the memory
limit being too low. Autoscaling couldn't add capacity during the
afternoon peak until the chart was reverted.

## Root cause
Kubernetes quantity suffixes are **case-sensitive**. Lowercase `m` is *milli*
(10⁻³), so `512m` is **0.512 bytes**. `M` is 10⁶ and `Mi` is 2²⁰. The API
server accepts `512m` as a valid quantity, because millicores use the same
syntax for CPU. Only the container runtime notices the limit is impossible.

The linter lowercased the suffix and mapped `m` → MiB, so it said
`512m` = 536,870,912 bytes. It also treated `1G` (1,000,000,000 bytes) as
`1Gi` (1,073,741,824 bytes), so its capacity math was off by 7% as well.
The validator and the cluster disagreed about what the config meant.

## Solution
- `parse_quantity` follows Kubernetes' rules exactly: case-sensitive
  suffixes, decimal (`n u m k M G T P E`) and binary (`Ki Mi Gi Ti Pi Ei`),
  and an error for unknown suffixes such as `mi`. It uses `Decimal`, so
  `1.5Gi` is exactly 1,610,612,736 bytes.
- `memory_limit_bytes` rejects memory limits below 6 MiB, which no real
  container can run in. When the value ends in `m`, the error says
  "lowercase 'm' means milli - did you mean 512Mi?".
- `lint_container_memory` reports each bad container by name, so CI fails
  before the chart reaches a cluster.

## Trade-offs
- The 6 MiB floor is a sanity check, not a sizing rule. Set a per-workload
  minimum too, since most JVM or Python services need hundreds of MiB.
- A better long-term fix is to reuse the real parser: validate with
  `kubectl apply --dry-run=server` or a policy engine (OPA Gatekeeper,
  Kyverno) that sees the same parsed values as the API server.
- Supporting exponent forms (`1e3`) and negative values was left out. The
  pattern rejects them, which is safe for limits.

## Run
```bash
python -m unittest -v test_solution.py
```
