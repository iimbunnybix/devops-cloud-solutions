# 138 · Upload workers died daily with "Too many open files", because every malformed file left its descriptor open

## Problem
A B2B analytics product lets customers upload daily sales reports as CSV. Import workers
(long-running processes, about 50,000 uploads per worker per day) open each file, parse
it and store the rows. Every day or so, workers began failing *everything*: imports,
database connections, even accepting health-check connections, all with
`OSError: [Errno 24] Too many open files`. The orchestrator restarted them, uploads in
flight were lost, and customers saw "import failed, try again". After a restart the
worker was fine for another day.

## Root cause
The import closed the file only on the success path:

```python
fd = open(path); rows = parse(read(fd)); close(fd)
```

When `parse` raised on a malformed upload (about 1 in 50), the function exited before
`close`, and the descriptor stayed open for the life of the process. A process may hold
only as many descriptors as its open-files limit (commonly a soft limit of 1024), and
sockets count against the same limit. In the test, each malformed upload leaks one
descriptor (20 per 1,000 uploads) and the worker gets EMFILE at upload **51,201**, right
after leak number 1,024. Nobody watched descriptor usage, so the first signal was the
outage.

## Solution
- **Close on every path.** `safe_import()` closes in a `finally` block, so success,
  `MalformedUpload` and any unexpected exception all release the descriptor. In real
  code, `with open(path) as file:` does exactly this and should be the only way files are
  opened. The fixed worker processes 60,000 uploads with zero descriptors left open.
- **Alert on headroom, not on failure.** `fd_usage_alert()` fires when open descriptors
  reach 80% of the limit. The leaking worker crosses it after 41,000 uploads (820 open),
  about 10,000 uploads (a few hours) before it would fail. On Linux the inputs come from
  counting `/proc/<pid>/fd` and the `Max open files` line of `/proc/<pid>/limits`.

## Trade-offs
- Raising `ulimit -n` only delays a leak; keep the limit sensible and fix the leak.
- CPython often closes an unreferenced file object immediately, which hides leaks in
  tests, but not when a traceback, a cache or a list of errors still references it, and
  not on PyPy. Python's `ResourceWarning` (enable with `-W error::ResourceWarning` in
  tests) reports file objects garbage-collected without being closed.
- An 80% threshold is crude for processes whose descriptor count legitimately jumps
  (connection pools under load). Alerting on steady growth over hours catches leaks
  earlier with fewer false alarms.
- The same pattern leaks sockets, database cursors, locks and temporary files: anything
  acquired must be released in `finally` or a context manager.

## Run
```bash
python -m unittest -v test_solution.py
```
