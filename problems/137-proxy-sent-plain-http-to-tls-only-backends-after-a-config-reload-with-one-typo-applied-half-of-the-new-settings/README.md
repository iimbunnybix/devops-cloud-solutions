# 137 · Proxy sent plain HTTP to TLS-only backends after a config reload with one typo applied half of the new settings

## Problem
An internal API gateway (a small proxy in front of the order services) re-reads its
config file when it receives `SIGHUP`, so config changes need no restart. A migration
moved the order backends to a new cluster that accepts only TLS. The change set
`upstream_hosts` to the new hosts and `upstream_tls = true`, and was rolled out with
`kill -HUP`. Within seconds every order request failed with connection resets, for 25
minutes, until someone restarted the gateways. The deploy tool had reported success; the
only trace was a `reload failed` line among thousands of access-log lines.

## Root cause
The reload applied each setting to the live config **as soon as that line parsed**.
Between the two changed settings sat `timeout_seconds = 5s`, which is not a number. The
reload raised on that line, after `upstream_hosts` had already switched to the new hosts
but before `upstream_tls` was set, leaving a combination nobody wrote: new TLS-only hosts
with TLS off. A failed reload is not supposed to change anything; this one changed half.
The test reproduces exactly that state.

## Solution
- **Build, validate, swap.** `build_config()` parses the whole file into a *new* immutable
  `ProxyConfig` (settings absent from the file keep their current value), then runs
  checks that need the whole config (non-empty host list, timeout in range). Only then
  does `SafeProxy.reload()` replace `self.config` in one assignment, so request handlers
  see the old config or the new one, never a mix.
- **Strict parsing.** Only `true`/`false` are booleans (`ture` is an error, not `False`),
  unknown keys such as `upstream_tsl` are rejected, and errors carry the line number.
- **Failed reloads are visible.** `last_reload_ok` and `last_reload_error` are meant to be
  exported as a metric and on the health endpoint, so a failed reload can fail the deploy
  or raise an alert, instead of the gateway quietly running old settings.

## Trade-offs
- All-or-nothing reload protects consistency, not correctness: a valid but wrong config
  (TLS still off, or the wrong hosts) is applied just as atomically. Validate configs in
  CI against the same parser, and canary reloads on one instance first.
- Requests already in flight keep the config object they started with. That is usually
  what you want; long-lived connections may need an explicit drain after a reload.
- Swapping a reference is atomic in CPython. In other runtimes use an atomic reference or
  a read-write lock; the point is one switch, never field-by-field mutation.
- Many proxies (nginx, HAProxy, Envoy) already work this way: they validate the new
  configuration and keep the old one when it fails. Home-grown reload code is where this
  goes wrong.

## Run
```bash
python -m unittest -v test_solution.py
```
