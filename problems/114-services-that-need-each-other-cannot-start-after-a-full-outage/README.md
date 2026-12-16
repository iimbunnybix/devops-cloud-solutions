# 114 · After a ten-minute power cut the platform stayed down for hours, because each service waited for another one to start

## Problem
A company runs its platform in one data center. After a short power cut the servers were
back within ten minutes, but the platform was not. The config service waited for DNS.
DNS waited for the login service. The login service waited for the config service. All
other services waited for these three.

Engineers restarted them again and again in different orders. Hours later somebody
started the config service by hand with a list of IP addresses, and then everything came
up.

Nobody had expected it, as every service was restarted weekly without trouble. The tests
show both sides: restarting any single service works, and starting from zero brings up
only `storage`.

## Root cause
The services formed a **circle of dependencies**:

`config -> dns -> login -> config` (read the arrow as "needs")

With normal restarts two of the three are always running, so the third one finds what it
needs. The circle matters only when all three are down together. The circle also grew
slowly: each dependency was added by a different team and was sensible on its own.

The release check restarted one service at a time, so it could not find the problem.

## Solution
- `cold_start_plan` checks whether everything can start **from zero**. If there is a
  circle, it raises `StartupCycle` and names it. Run it in CI for every change to the
  dependencies.
- The circle has to be broken at one point. Here the config service keeps **a copy of the
  last known DNS answers** on disk (`starts_from_saved_copy`). It can start with slightly
  old addresses and gets fresh ones once DNS is up.
- The function then returns the starting order in waves: storage, config, login, dns, shop.
  Keep it in the emergency handbook.

## Trade-offs
- The check is only as good as the list of dependencies. People forget to add some, so
  compare the list with real network connections, and switch on a test environment from
  zero now and then. That is the only full proof.
- A saved copy can be too old or missing, for example on a new server. Refresh it
  regularly and raise an alert when it is old.
- Choose carefully where to break the circle. Old DNS answers are usually harmless; old
  login data could let in people whose access was removed.
- The plan says what may start, not when it is ready. Services still need health checks and
  should retry while a dependency is starting.
- The message shows one circle at a time. After fixing it, run the check again.

## Run
```bash
python -m unittest -v test_solution.py
```
