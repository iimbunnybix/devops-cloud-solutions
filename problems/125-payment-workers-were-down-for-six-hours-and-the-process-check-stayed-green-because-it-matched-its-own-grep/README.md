# 125 · Payment workers were down for six hours and the process check stayed green because it matched its own grep

## Problem
A billing team runs four `payment-worker` processes on each of its VMs. They take card
payments off a queue. Monitoring is a small script that runs every minute:

```bash
ps -eo pid,ppid,args | grep payment-worker | wc -l
```

and reports "running" when the count is above zero.

After a library upgrade, the workers crashed on start-up on one VM. The check stayed green.
The queue grew for six hours until a customer-support lead noticed that card payments from
the morning were still "pending". Thousands of orders shipped late and some customers paid
twice by retrying with another card.

## Root cause
The check matched **any line that contains the text**, and several lines on the host do even
when no worker runs:

- the `grep payment-worker` command of the check itself (it runs while `ps` lists processes);
- the check script, whose own arguments contain the name;
- an engineer's `vim /etc/payment-worker.conf` and `tail -f /var/log/payment-worker.log`;
- a different program, `payment-worker-legacy`.

In the tests these give a count of 5 with zero workers alive. The `grep` line alone is enough
to keep the check green forever. "At least one" was also the wrong threshold: three dead
workers out of four would never alert.

## Solution
- **Match the program, not text.** `program_name` splits the command line like a shell and takes
  the name of the program it runs (`os.path.basename` of the first word). For interpreters
  (`python3`, `node`, ...) it skips interpreter options and takes the script name.
  `payment-worker-legacy` and `vim payment-worker.conf` no longer match.
- **Skip the checker** and the commands it starts (by PID and parent PID).
- **Check the expected count**: alert with "3 of 4 workers running" when one dies, not only
  when all are gone.
- Broken quoting in a command line falls back to splitting on spaces instead of crashing.

## Trade-offs
- The best fix is not to look for processes by name at all: run workers under systemd,
  supervisord or Kubernetes and monitor their state (`systemctl is-active`, restart counts),
  or have the workers report a heartbeat or queue-consumption metric. A running process can
  still be stuck; only a heartbeat or "messages processed" metric proves it works.
- `pgrep -x payment-worker` matches the exact process name and never matches itself. Note that
  the Linux process name is cut to 15 characters, so `pgrep -x` cannot find `payment-worker-legacy`;
  `pgrep -f` matches the whole command line again and has the same false matches as `grep`.
- The old shell trick `grep [p]ayment-worker` stops the grep from matching itself but not the
  editor, the `tail` or the similarly named program.
- Matching the program name still trusts the name: a renamed binary or a wrapper script needs
  the check updated.

## Run
```bash
python -m unittest -v test_solution.py
```
