# 113 · Restarting a small report service shut down the production database on the same server

## Problem
A company runs a report service and a database on one server. The report service
writes its process id (PID) to `report-service.pid`, and the restart script runs
`kill $(cat report-service.pid)`.

One night the server lost power. The next morning an engineer saw that reports were
missing and ran the restart script. The script printed "stopped", and every
application lost its database connection. The test replays it: the report service had
PID 812 before the power cut, the database got PID 812 after it, and the script kills
the database.

## Root cause
**A PID identifies a process only while that process is running.** Afterwards the
system gives the number to another process. Two things then came together:
- The service normally deletes its PID file when it exits. In a power cut it could
  not, so the old file was still there after the reboot.
- The script checked only that *some* process had the number, not that it was the
  report service.

Reuse is especially likely after a reboot, because PIDs start again from low numbers
and services start in roughly the same order.

## Solution
- `write_pid_file` stores the PID **and the start time** of the process. A process
  that gets the number later has a later start time.
- `stop` kills a process only if both values match. Otherwise the service is already
  gone, so the script removes the old file and reports `not running`.
- A damaged file, or an old one that contains only a number, does not prove anything,
  so nothing is killed.

Comparing the process name instead is not enough. It would still hit another copy of
the same program, which one of the tests shows.

## Trade-offs
- On a real Linux server, read the start time from `/proc/<pid>/stat` (field 22). It
  counts from boot, so store the boot id (`/proc/sys/kernel/random/boot_id`) as well.
- The process could still end between the check and the kill. Linux closes this last
  gap with `os.pidfd_open` and `signal.pidfd_send_signal`: open the handle, check, then
  send the signal through the handle.
- When you first release this, services started by the old version have files without
  a start time. `stop` will not kill them, so stop those once by hand.
- A service manager such as systemd tracks its own child processes and needs no PID
  file. If you can use one, that is the better solution.
- Keeping PID files in `/run`, which is emptied at boot, removes the reboot case but
  not the case of a crash on a server that stays up.

## Run
```bash
python -m unittest -v test_solution.py
```
