# 100 · Control plane was back after a 2-hour outage, but half the agent fleet stayed offline for another hour

## Problem
Every host runs a monitoring agent that keeps a connection to a central
control plane (config pushes, health reports, remote commands). When the
control plane had a 2-hour outage, all agents lost their connections and
started reconnecting with exponential backoff.

When the control plane came back, the dashboard showed agents trickling in
over hours instead of minutes. In the simulation in the tests (1,000 agents,
seed 42) the **median agent reconnected 57 minutes** after recovery
(3,425 s) and the **last one after 8.5 hours** (30,588 s). During that time
those hosts received no config updates and their health was unknown, so
on-call could not tell which hosts were really healthy.

A second effect showed up later: an hour after reconnecting, a 10-second
network blip disconnected an agent again, and it stayed offline for about
**5 hours** (17,847 s) because its backoff picked up where the long outage
had left it.

## Root cause
The backoff had jitter but **no ceiling and no reset**:
- The wait doubled after every failure: 1 s, 2 s, 4 s, ... After the
  failed attempts in a 2-hour outage (13 to 17 in the simulation, because
  jitter makes waits average half the ceiling) the next wait could be up to
  8,192 s or more. An agent that failed one last time just before recovery
  slept for that whole period before even trying again. How long an agent
  stays offline after recovery grows with how long the outage lasted.
- The failure counter was never reset after a successful connection, so the
  next unrelated disconnect started at a huge wait.

Jitter (problem 001) spreads retries so they do not arrive together; it does
not limit how long one agent waits. That limit was simply missing.

## Solution
`CappedBackoff`:
1. **Cap**: the ceiling is `min(1 s * 2^failures, 60 s)`. After about 6
   failures every agent tries at least once a minute, however long the
   outage lasts.
2. **Full jitter** below the ceiling (`uniform(0, ceiling)`), so 1,000
   agents still reconnect spread across that minute instead of in a burst.
3. **Reset on success**: `on_success()` sets the failure count back to 0, so
   a later blip starts again at 1 s.

With the same seed, the median agent reconnects **18 s** after recovery and
the slowest **58 s**; the later 10-second blip costs **14 s** extra offline
instead of 5 hours.

## Trade-offs
- A cap means a long outage receives a steady load of about
  `agents / 30 s` attempts on average (half the cap, because of full jitter);
  for 1,000 agents that is ~33 connection attempts per second. Size the cap
  so that load is cheap for the control plane, or make the server reject
  early (cheap 503 before TLS work) during outages.
- A lower cap gives faster recovery but more load during the outage; 30-300 s
  are common choices for background agents.
- Resetting on the first successful connection can cause rapid loops if the
  server accepts and then immediately drops connections. A common refinement
  is to reset only after the connection has stayed healthy for a while.
- When recovery is announced by the server (or by DNS / a status endpoint),
  the control plane can also tell agents a `Retry-After`, which beats any
  client-side guess.

## Run
```bash
python -m unittest -v test_solution.py
```
