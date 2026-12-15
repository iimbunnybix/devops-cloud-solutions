# 112 · The old checkout came back for everyone when the feature flag service went down

## Problem
A shop moved all customers to a new checkout, controlled by the feature flag
`new_checkout`. Three months later the hosted flag service had an outage. The
shop itself was healthy, but every customer was suddenly sent to the **old**
checkout, whose payment credentials had already been removed. Nobody could pay
until the flag service recovered, and no deployment could explain the change.

## Root cause
The flag client asked the service on every check and treated any failure as
`False`. "I do not know" became "off". That is a reasonable answer on the day a
feature is new, but after a full rollout "off" means switching production to a
path that nobody has tested for months. A helper service had become a hard
dependency of checkout, and every other flag changed at the same moment too.

## Solution
- **Checks never use the network.** `is_enabled` reads from memory, and a
  background `refresh` updates the values.
- **An outage changes nothing.** If `refresh` fails, the last received values stay
  in use.
- **Restarts are covered.** The values are also saved to a local file, written to
  a temporary file first and then swapped in. A process restarted during the
  outage loads them; a damaged file is ignored.
- **Each flag has its own default** for a brand-new server that has neither memory
  nor file. Part of completing a rollout is changing this default to "on".
- **Stale values raise an alert.** `is_stale` is true after 300 seconds without a
  successful refresh, so the outage is noticed although customers are not
  affected.

## Trade-offs
- During an outage a flag cannot be switched off either. If flags are used as
  emergency switches, add a second way to set them, such as an environment
  variable or a file that operators can edit.
- Processes refresh at different times, so for a short time some servers use the
  new value and others the old one. This is also true without an outage.
- A file inside a container is lost when the container is replaced. Use a volume
  on the node, a small relay service in your own network, or include a recent
  copy of the flags in each build.
- The best protection is removing flags, and the old code path, soon after the
  rollout is complete.

## Run
```bash
python -m unittest -v test_solution.py
```
