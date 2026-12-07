# 095 · Checkout latency climbed for three hours during a flash sale, with the autoscaler stuck at its max and no one paged

## Problem
A checkout API runs on Kubernetes with a Horizontal Pod Autoscaler (HPA):
target 60% CPU, 3 to 20 replicas. On a normal evening it uses about 8 cores
of CPU and runs 14 pods at 57%.

A flash sale pushed demand to about 19 cores' worth of work. The HPA scaled to
20 pods and stopped there: its formula wanted **29** pods, but 20 was the
ceiling. Each pod's worker pool filled up at about 85% CPU, so extra requests
waited in a queue instead of using more CPU. The per-pod CPU average sat at a
flat **85%** for three hours. The only capacity alert paged at a 90% CPU
average, so it never fired.

In the simulation (one sample per minute, 100 requests per second per core),
the pods fell 2 cores short, so about **12,000 requests per minute** piled up,
**2.16 million** over the surge. Customers saw checkout time out. The team
found out from support tickets and a sales dashboard, not from monitoring.

## Root cause
- The alert watched a **symptom that saturates**. When the bottleneck is a
  worker pool, a connection pool or a queue, CPU stops rising long before the
  service is overloaded. "85% average" looked busy but not alarming.
- Nothing watched the **autoscaler's own state**. When the HPA is at
  `maxReplicas` and still wants more pods, the system has run out of
  automatic help. Kubernetes reports this as the `ScalingLimited` condition,
  but no one alerted on it.

## Solution
`SaturationAlert` in `solution.py` checks each HPA snapshot:

1. **At the ceiling**: `current_replicas >= max_replicas`.
2. **Still wants more**: CPU is more than 10% above the target (the HPA's own
   tolerance), so its scaling formula `ceil(current * cpu / target)` asks for
   more than the max allows. Being at max alone is fine: that can be a peak the
   max was sized for. High CPU below max is fine too: the HPA is about to add
   pods.
3. **Sustained**: both must hold for 15 minutes in a row, measured with an
   injected clock. Any sample that is not saturated resets the timer, and so
   does a gap of more than 5 minutes between samples. The alert fires once and
   resolves when saturation ends (for example, when someone raises the max).

In the simulated surge, the old alert never fires in 180 minutes. The new
alert pages at minute 45, 15 minutes after the surge starts, and resolves at
minute 210 when demand drops. A 5-minute spike to max does not page.

## Trade-offs
- 15 minutes is a judgment call. It skips short peaks, but a fast surge still
  runs 15 minutes of backlog before anyone is paged. Services with tight
  latency SLOs can use a shorter window, or add an alert on queue depth or
  latency (the user-facing signal) on top of this one.
- A single non-saturated sample resets the timer. A load that wobbles around
  the threshold can keep it from firing. The fix for that is "saturated for
  most of the window" rather than "every sample" (see 069).
- The demand signal is CPU, the same metric the HPA scales on. When CPU is
  not the bottleneck (see 037: I/O-bound queue workers), saturation should be
  judged on the metric the HPA actually uses.
- This finds the problem. It does not fix it. Responders still need room to
  act: node and quota headroom, and a max that can be raised safely without
  the database running out of connections.

## Run
```bash
python -m unittest -v test_solution.py
```
