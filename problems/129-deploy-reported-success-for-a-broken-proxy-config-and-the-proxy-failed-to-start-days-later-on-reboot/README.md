# 129 · Deploy reported success for a broken proxy config, and the proxy failed to start days later on reboot

## Problem
The edge proxies in front of a booking site are configured by a deploy job: it writes
`/etc/proxy/proxy.conf` and sends the proxy a reload signal. One change pointed the
upstream at a new app version but lost the `=` on that line. The job printed "success",
the change was marked done, and traffic kept flowing, so nobody noticed that the new
upstream was never used.

Four days later the cloud provider rebooted the proxy nodes for host maintenance. On
boot the proxy read the same file, refused to start, and the site was down until an
engineer found the typo in the error log. The log line from the original reload had been
there all along: "reload rejected, keeping old config".

## Root cause
A reload is a fire-and-forget signal. Proxies such as nginx and HAProxy deliberately keep
serving with the old config when a reload fails, so a bad reload causes no visible error.
The deploy treated "file written and signal sent" as "new config running". It never
checked the config before installing it and never asked the proxy what it was running,
so the broken file sat on disk as a time bomb for the next full start.

## Solution
`safe_deploy` turns the deploy into three checked steps:

1. **Validate first.** Parse the candidate with the same parser the proxy uses (in real
   life `nginx -t -c candidate.conf` or `haproxy -c -f candidate.cfg`). An invalid
   config fails the deploy and never reaches the live path.
2. **Install atomically, then reload.** Write to a temp file and rename it over the live
   one, so a reader never sees a half-written file.
3. **Confirm.** Compare the config hash the running proxy reports with the hash of the
   file just deployed. If they differ (reload rejected, signal lost, wrong process
   reloaded) the deploy fails and the previous file is restored, so the next restart
   still starts.

In the tests the broken config from the incident fails the deploy, the live file stays
unchanged, a simulated reboot still starts the proxy, and a lost reload signal is
caught by the hash check.

## Trade-offs
- The proxy must expose what it is running (a status endpoint, a metric with the config
  hash, or a config "generation" number). Many proxies need a small template or Lua/admin
  hook to report this.
- Validation only catches what the validator knows. A config that parses but points at a
  dead upstream still needs health checks and a canary after the reload.
- Restoring the old file assumes it was good; keep the last known-good config versioned
  (for example in git or the deploy tool) rather than relying on the copy on disk.
- An alternative is immutable nodes: bake the config into a new image and replace nodes,
  so "reload" and "restart" can never disagree, at the cost of slower changes.

## Run
```bash
python -m unittest -v test_solution.py
```
