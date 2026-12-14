# 110 · Scaled checkout from 3 to 9 pods, but the new pods got no traffic because clients kept their old HTTP/2 connections

## Problem
The checkout service is called by 30 API-gateway instances over HTTP/2. On a
sale day its 3 pods ran out of CPU and checkout latency climbed, so on-call
scaled the deployment to 9 pods. The new pods became Ready, but their CPU
stayed near zero: an hour later (in the test) the 3 old pods still carried
all **30** connections, **10** each, and the 6 new pods carried **0**. The
slowdown lasted until someone restarted the gateways by hand, and the
autoscaler, seeing high average CPU, kept asking for even more pods that
also sat idle.

## Root cause
The load balancer in front of checkout works per **connection**, not per
request. HTTP/2 and gRPC clients open one connection and multiplex every
request over it for as long as it stays healthy, which can be days. A pod is
chosen only when a connection opens, so pods added later are never chosen
while every client already has a connection. Scaling out adds capacity that
no traffic can reach.

This is not about instances that are slow while warming up (033, 103) or a
balancer herding onto a new node: here the balancer is never asked at all.

## Solution
`solution.py` caps the lifetime of every connection:
1. **Maximum connection age** (`MAX_CONNECTION_AGE_SECONDS = 300`, like
   gRPC's `MAX_CONNECTION_AGE` or Envoy's `max_connection_duration`). When a
   connection is older, the server sends GOAWAY and the client reconnects;
   the new connection goes through the balancer, which now knows all 9 pods.
2. **Jitter** (`AGE_JITTER_FRACTION = 0.10`): each connection's age limit is
   300-330 s, chosen at random. Without it, all 30 connections opened
   together would reconnect in the same second (30 at once in the test);
   with it, reconnects spread over 21 different seconds between 302 s and
   330 s, never more than 3 in one second.

After one maximum age (331 s in the test) every pod has 3 or 4 connections
instead of 10 / 0, with no gateway restarts.

## Trade-offs
- New pods get traffic only after up to 330 s. A shorter age rebalances
  faster but costs more TLS handshakes and connection setup; minutes is a
  common choice.
- Per-connection balancing stays coarse: 30 connections over 9 pods is 3 or
  4 each, a 33% difference. Request-level balancing (a client-side balancer
  holding connections to every pod, or an L7 proxy/service mesh) removes
  this but adds a component.
- In-flight requests on a closing connection must finish; GOAWAY allows that,
  but servers need a grace period (`MAX_CONNECTION_AGE_GRACE`) longer than
  the slowest request.

## Run
```bash
python -m unittest -v test_solution.py
```
