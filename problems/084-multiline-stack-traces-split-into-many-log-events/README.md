# 084 · Error-rate alerts fired 30 times too often, and every stack trace showed up as dozens of unrelated "errors"

## Problem
A checkout service (Python workers plus a Java inventory service) ships its
logs to a central index through a node-level log shipper. Error-rate alerts
are built on "count of events with level ERROR per minute". After the
shipper was moved to a new config, the error-rate alert paged on every small
blip: 10 failed payments in a minute showed up as **310** errors. Error
grouping in the log UI was useless too: the top "error" was
`    step3(order)`, and searching for `ValueError: card declined` found the
exception line on its own, without the order id from the line that logged it.
On-call started muting the alert.

## Root cause
The new shipper config had no multiline rule, so it indexed **every
physical line as its own event**, and lines without a level (stderr output)
were tagged ERROR. A Python exception logged with `logger.exception` is many
lines: the header with timestamp and level, `Traceback (most recent call
last):`, two lines per frame, and the exception line. With 14 frames that
is **31 lines, so 31 ERROR events** (`naive_events`). A Java trace with 5
frames and a `Caused by:` chain is 10 events. The exception line, the most
useful line, became a separate event with no request context.

## Solution
`MultilineAggregator` rebuilds events as the stream arrives:
1. **Start rule.** A line that begins with a timestamp and a level
   (`2026-11-30 10:00:01,123 ERROR ...`, ISO `T`/`Z` forms and `[WARN]` are
   accepted) starts a new event and completes the previous one.
2. **Continuation rule.** Every other line (indented `File ...` frames,
   `Traceback`, `Caused by:`, `\tat ...`, `... 5 more`, the exception line)
   is appended to the open event. A continuation with nothing open
   (the shipper started mid-trace) starts an `UNKNOWN` event so the rest of
   the trace still stays together.
3. **Caps.** At most `max_lines` (200) lines and `max_bytes` (32 KiB) per
   event. Extra lines are dropped and counted in `dropped_lines`, so one
   runaway trace cannot use unbounded memory or index space, and it still
   counts as one error. An oversized header is cut at a UTF-8 character
   boundary.
4. **Idle flush.** The last event is only complete when the next header
   arrives, which may be minutes later. `poll(now)` flushes it once
   `idle_timeout` (2 s) has passed without a new line; `close()` flushes on
   shutdown. Time comes from the caller, so tests use a fake clock.

Result: one traceback is **1** ERROR event with all 31 lines, 10 failed
payments count as **10** errors instead of 310, and `exception_name` groups
them under `ValueError`.

## Trade-offs
- Anything that is not a header is treated as a continuation. An app that
  prints unformatted lines (plain `print`) gets them glued to the previous
  event. Requiring a standard log format, or adding explicit continuation
  patterns, avoids this.
- The idle timeout delays the last event by up to 2 s; a shorter timeout can
  split a trace written slowly by a busy process.
- The line cap keeps the head of the trace. For Python the exception line is
  at the end, so very deep tracebacks lose it; keeping the last few lines as
  well is a possible extension.
- The best fix is at the source: log as structured JSON with the stack trace
  in one field, so no line-joining guesswork is needed. Multiline joining is
  for apps you cannot change.

## Run
```bash
python -m unittest -v test_solution.py
```
