# 103 · Scale-out during a traffic spike added no capacity: new instances were killed while booting

## Problem
A ticketing site runs its API on an auto-scaling group of VMs behind a load
balancer. When a big concert went on sale, traffic tripled and the group
scaled out as designed, but the new instances never took traffic. The
instance list kept changing: new IDs appeared, lived for about a minute and a
half, and were terminated as unhealthy. The existing instances stayed
overloaded for 40 minutes and the sale was paused. A release the week before
had added a product-catalogue cache warm-up at startup, raising boot time
from about 40 s to about 150 s. Nobody connected that to the health-check
settings.

In the simulation (4 desired instances, health checks every 10 s, 30
minutes), the original settings kill each 150 s-boot instance at **80 s**,
launch **92** instances and terminate **88** of them before they ever became
healthy, and end with **0** healthy instances. With 40 s boots the same
settings work, which is why the problem appeared only after the release.

## Root cause
The group's **health-check grace period** was a fixed 60 s. After it, three
failed checks (at 60, 70 and 80 s) marked the instance unhealthy and the
group replaced it. Any instance whose boot takes longer than
grace + threshold × interval (80 s) can never pass, and its replacement boots
just as slowly, so the group loops forever. A setting that encoded "how long
boot takes" silently became wrong when the application changed, and nothing
noticed that instances were dying without ever having been healthy.

## Solution
`solution.py`:
1. **Readiness instead of a timer.** `should_terminate` does not count
   failures while an instance is still booting. Only after the instance has
   been healthy once does the usual 3-failed-checks rule apply. In
   production this is a lifecycle hook: the instance signals "ready" when its
   own readiness check passes, and only then joins the load balancer and the
   health checks.
2. **A hard boot deadline** (600 s) still replaces an instance that never
   becomes ready, so a hung boot does not hold a slot forever.
3. **A loop breaker.** `check_loop_breaker` counts instances that died
   without ever being healthy. After 3 in a row it pauses replacement and
   raises an alert, because a bad image or config will fail on every new
   instance and replacing only burns money and hides the cause.

With the fix the 150 s-boot group reaches 4 healthy instances with no
terminations; a never-booting image is replaced once (4 instances), then
replacement pauses with one alert.

## Trade-offs
- A long boot deadline means a truly stuck instance holds capacity for up
  to 10 minutes. Set it from measured boot times (p99 plus margin) and alert
  when boot time trends up, so the deadline is never the first signal.
- Pausing replacement during an incident can leave the group under capacity;
  that is deliberate, because a human must fix the image. Keep the last good
  launch template ready for rollback.
- The real cure for slow boots is making them faster: pre-baked images, lazy
  cache warm-up, or warm pools of pre-initialised stopped instances.

## Run
```bash
python -m unittest -v test_solution.py
```
