# 104 · Every deploy took 30 seconds per pod and dropped requests: the app never received SIGTERM

## Problem
A logistics company runs its shipment-tracking API on Kubernetes, 40 pods.
The service had careful graceful-shutdown code: on SIGTERM it stops accepting
work, finishes in-flight requests and exits. Yet every rolling deploy took
about 30 seconds per pod, the error dashboard showed a burst of 502s and
connection resets each time a pod was replaced, and the "shutting down"
log line from the shutdown handler never appeared in any log. Deploys were
moved to night-time because of the errors.

In the simulation (3 requests in flight at stop time, 3 s per request, a new
keep-alive request every second until the app knows it is stopping, 30 s
grace period): with a shell as PID 1 the container takes **30 s** to stop,
is SIGKILLed and **drops 2** requests; with the app receiving SIGTERM it
exits after **3 s** with **0** dropped.

## Root cause
The Dockerfile used the shell form `CMD python server.py`. Docker turns that
into `/bin/sh -c "python server.py"`, so `sh` is PID 1 and the app is its
child. On termination the runtime sends SIGTERM **only to PID 1**:
- `sh` does not forward signals to its child while waiting for it;
- the Linux kernel does not apply default signal actions to PID 1 in a
  namespace, so a PID 1 without a SIGTERM handler simply ignores it.

Nothing happened until the grace period expired; then SIGKILL hit every
process, cutting off whatever was in progress. The same happens with
`["sh", "-c", "migrate && python server.py"]` wrapper scripts.

## Solution
`solution.py` models the stop sequence (`simulate_stop`) and adds a check,
`forwards_signals`, that can run in CI on Dockerfile `CMD`/`ENTRYPOINT`
lines. Any of these fixes makes SIGTERM reach the app:
1. **Exec form**: `CMD ["python", "server.py"]` makes the app PID 1.
2. **`exec` in wrappers**: `sh -c "migrate && exec python server.py"` makes
   the shell replace itself with the app.
3. **A tiny init**: `ENTRYPOINT ["tini", "--"]` (or `docker run --init`,
   `dumb-init`) forwards signals to the child and also reaps zombie
   processes.

The check flags shell form and `sh -c` without `exec`, and accepts exec form,
`exec` wrappers, tini and dumb-init.

## Trade-offs
- An app running as PID 1 must also reap any child processes it spawns, or
  zombies accumulate; that is the reason to prefer a tiny init when the app
  starts subprocesses.
- The app receiving SIGTERM is necessary but not sufficient: the load
  balancer may still route to the pod for a few seconds. Keep a short
  `preStop` delay so endpoints are removed before draining (problem 011
  covers draining itself).
- The text check is a heuristic for common forms; it cannot see what a
  wrapper script file does. Test real shutdown in CI: start the container,
  `docker stop` it, assert it exits well before the grace period with the
  shutdown log line.

## Run
```bash
python -m unittest -v test_solution.py
```
