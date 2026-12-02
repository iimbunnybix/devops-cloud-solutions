# 086 · A 50% traffic bump scaled the checkout service from 10 to 50 pods in four minutes, then back to 15

## Problem
The checkout service is a JVM app behind a CPU-based autoscaler (target
60% CPU, 2-50 pods). Each pod handles about 1,000 requests a minute at full
CPU. For its first 3 minutes a new pod is not ready: it burns a full core
on JIT compilation and cache loading and serves no traffic.

At 10:00 a promotion email raised traffic from 6,000 to 9,000 requests a
minute. Fifteen pods would have been enough. Instead the autoscaler went
10 → 15 → 24 → 39 → 50 pods in four minutes, stayed at the maximum while
the new pods warmed up, then dropped back to 15. The cluster autoscaler
added nodes for the burst, the pod quota was exhausted (so a separate
deployment that hour failed to schedule), and with bursty traffic the
cycle repeated several times a day.

## Root cause
The scaler used the textbook formula
`desired = pods × average CPU / target` and averaged CPU over **every**
pod, including ones still warming up. A warming pod reports 100% CPU while
doing no useful work, so each scale-up raised the average instead of
lowering it, and the next evaluation added even more pods. In the
simulation, 10 serving pods at 90% plus 5 warming pods at 100% average
93%, so the scaler asks for **24** pods when 15 is right; the feedback loop
reaches the **50-pod maximum** and wastes **157 pod-minutes** compared with
the fixed scaler in a single surge.

## Solution
`fixed_desired_pods` ignores CPU from pods younger than
`INITIALIZATION_PERIOD_MINUTES`, the same idea as Kubernetes' HPA
`--horizontal-pod-autoscaler-cpu-initialization-period` (which also
ignores not-ready pods):

- The desired size is the total CPU of initialized pods divided by the
  target, so while new pods warm up the decision rests on the pods that are
  actually serving traffic. The surge scales once, to 15, and stays there.
- If no pod is initialized yet, it keeps the current size: there is no
  trustworthy signal.
- It never scales below the number of pods still warming up, so a scale-up
  is not cancelled before it has had a chance to help.

## Trade-offs
- The initialization period must be at least the real warm-up time. Too
  short and the loop returns; too long and genuine load increases right
  after a scale-up are ignored for longer than needed. Measure startup CPU
  per release, since warm-up time changes with the code.
- Reducing warm-up itself (class data sharing, AOT compilation, loading
  caches lazily) shrinks both the CPU spike and the time new capacity is
  unavailable.
- A scale-up stabilization policy (limit pods added per minute) also caps
  the damage but does not fix the wrong signal; it just slows the runaway.
- Scaling on a traffic metric (requests per pod) avoids the problem because
  warming pods serve no requests, but needs a reliable per-pod capacity
  number.

## Run
```bash
python -m unittest -v test_solution.py
```
