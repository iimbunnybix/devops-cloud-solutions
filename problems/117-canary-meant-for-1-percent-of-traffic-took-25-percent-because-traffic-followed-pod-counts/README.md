# 117 · Canary meant for 1% of traffic took 25% because traffic followed pod counts

## Problem
A payments team runs its checkout service on Kubernetes. The rollout plan for every release
says: "canary at 1% for 30 minutes, then 10%, then 100%". The deploy script carried this
out by starting one pod of the new version with the same labels as the stable pods, so the
existing Service sent it traffic.

That worked well enough on the big production cluster, where one canary next to 99 stable
pods really is about 1%. Then the service was moved to a new region with only 3 stable pods.
The next release had a bug in the card-validation step. Within minutes a quarter of all
checkout attempts in the region failed, and the error-rate alert fired before the canary
analysis did. The "1% canary" had been serving **25%** of traffic.

The tests reproduce it: with 3 stable pods and 1 canary pod, a round-robin balancer sends
2,500 of 10,000 requests to the canary. With 20 stable pods it would be 1/21, about 4.8%.

## Root cause
A Kubernetes Service (and most simple load balancers) spreads requests evenly over **pods**.
It has no idea which pods are the canary. The canary's share was therefore

`canary pods / all pods`

and the only knob was the number of pods. The "1%" in the rollout plan was never configured
anywhere; it was an assumption that only held for a fleet of about 100 pods, and the
smallest possible canary (one pod) is a large share of a small fleet.

## Solution
Route in two steps, so the split is a setting and not a side effect:

1. **Choose the version** by an explicit weight in basis points (1% = 100 out of 10,000).
   `choose_version` adds the weight to a running credit and gives the request to the canary
   each time the credit passes 10,000. This sends exactly 100 of every 10,000 requests to
   the canary, evenly spaced (requests 100, 200, 300, ...), with no randomness to make tests
   flaky.
2. **Choose a pod** within that version by round-robin.

The tests check that the canary gets exactly 1% for fleets of 2+1, 3+1, 20+1, 5+5 and 1+4
pods, that each version's pods share their slice evenly, and that impossible settings (a
weight with no canary pods, a weight above 100%) are rejected instead of silently routing
somewhere else.

In a real cluster this is what a weighted route does: an Ingress canary annotation, a
service-mesh `VirtualService` weight, a Gateway API `HTTPRoute` `backendRefs` weight, or two
target groups with weights on a cloud load balancer.

## Trade-offs
- Weighted routing needs a component that understands versions (ingress, mesh or a load
  balancer with weighted target groups). Plain Services cannot do it.
- 1% of a small region may be only a few requests per minute, too few for the canary
  analysis to tell good from bad. Either wait longer at each step or base the analysis on a
  minimum number of requests rather than on time.
- With a fixed weight, one canary pod in a big fleet can be overloaded if the weight is high
  (for example 50% on 1 pod next to 50 stable pods). Scale the canary pods with its weight.
- Per-request splitting sends the same user to both versions. If versions must not mix in one
  session (changed APIs, cached assets), split by a hash of the user ID instead.

## Run
```bash
python -m unittest -v test_solution.py
```
