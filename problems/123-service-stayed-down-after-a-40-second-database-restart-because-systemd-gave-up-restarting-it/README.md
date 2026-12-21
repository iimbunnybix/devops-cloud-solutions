# 123 · A 40-second database restart took the order service down until somebody started it by hand

## Problem
An order service runs on a virtual machine under systemd with `Restart=always`. The team
believed that it would always come back by itself. During planned maintenance the database
was restarted, which took 40 seconds. The database came back, the order service did not.

Nobody was paged, because the maintenance was announced and the team expected a short
interruption. Customers reported it.

## Root cause
"Always" has a limit. Unless the service file says otherwise, systemd waits 0.1 seconds
between restarts and **gives up when a service has been started 5 times within 10 seconds**.

The order service stops at once if it cannot reach the database. In the simulation it runs
for 0.1 seconds before it stops, so its 5 starts are used up after **1 second**. The
database needed 40. After giving up, the supervisor does nothing more, even when the
database is back.

An interruption of half a second does not show the problem, and that was all the team had
ever tested.

## Solution
- `patient_policy` computes a restart delay that can never reach the limit: 10 seconds
  divided by 5 starts is 2 seconds. In the simulation the service is running again **2
  seconds** after the database, on its 21st start.
- `can_give_up` checks a policy without running it. Use it in CI for all service files.
- An alert fires when the service has been down for 2 minutes, whether the supervisor is still
  trying or not.

In a service file this means `RestartSec=2`. Setting `StartLimitIntervalSec=0` switches the
limit off completely.

## Trade-offs
- A service with a real defect is now restarted forever. That is why the alert is necessary
  (see problem 074).
- The delay also applies to a single crash, which now costs 2 seconds instead of 0.1.
- Many machines that retry every 2 seconds can overload a database that is just starting.
  Add a random part to the delay for large fleets.
- It is better still if the service keeps running and retries the connection itself. Then it
  can answer health checks and explain what it is waiting for.
- The simulation uses a fixed crash time and a simplified version of systemd's counting.

## Run
```bash
python -m unittest -v test_solution.py
```
