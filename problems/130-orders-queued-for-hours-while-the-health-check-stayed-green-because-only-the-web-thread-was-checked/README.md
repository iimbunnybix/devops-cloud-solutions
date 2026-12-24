# 130 · Orders queued for hours while the health check stayed green, because only the web thread was checked

## Problem
An order-export service sends paid orders to the warehouse system. Each pod runs a small
web server (for `/healthz` and admin endpoints) and, in the same process, a background
thread that consumes export jobs from a queue. One evening a malformed order message made
the consumer thread raise an exception it did not catch, and the thread ended.

The web server kept running, so `/healthz` kept returning 200. Kubernetes saw a healthy
pod and never restarted it. Orders stopped reaching the warehouse for over three hours,
until the warehouse team asked why no picking lists had arrived. In the simulation, a
crash after 100 jobs leaves the remaining 5,000 jobs untouched for three hours with zero
restarts.

## Root cause
The health check answered the question "can the web server respond?" when the pod's real
job was "is the queue being consumed?". An uncaught exception in a Python thread ends
only that thread; the process and its other threads carry on, so nothing outside the
process noticed. A hung consumer (stuck on a lock or a call without a timeout) would have
looked exactly the same.

## Solution
- The worker records a **heartbeat timestamp on every loop iteration**, including idle
  polls of an empty queue, so a quiet night does not look like a dead worker.
- `/healthz` (`health`) fails when the worker is not alive (in real code
  `thread.is_alive()`) **or** its heartbeat is older than 60 seconds, which also catches
  a hung worker whose thread still exists.
- With the usual probe settings (every 10 seconds, restart after 3 failures in a row) the
  pod is restarted 30 seconds after the crash in the simulation. The malformed message
  goes to a dead-letter queue, and the 5,000 waiting jobs are all processed within the
  three hours.

## Trade-offs
- The heartbeat limit must be longer than the slowest normal job, or long jobs will look
  hung; for long jobs, heartbeat from inside the job (per batch or per page) instead.
- A failing health check restarts the pod, so a message that crashes the worker every
  time must be moved to a dead-letter queue after a few attempts, or the pod will
  restart forever.
- Catching exceptions in the worker loop (log, dead-letter, continue) prevents this
  particular crash; the heartbeat check is still needed for crashes and hangs nobody
  predicted.
- An alternative is to run the consumer as its own process or deployment, so the
  orchestrator watches it directly, and to alert on queue age (oldest message) as a
  second line of defence.

## Run
```bash
python -m unittest -v test_solution.py
```
