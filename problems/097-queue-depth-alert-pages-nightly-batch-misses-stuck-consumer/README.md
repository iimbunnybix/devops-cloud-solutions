# 097 · Queue-depth alert paged on-call every night at 02:00, but a stuck consumer went unnoticed for 84 minutes

## Problem
An order-events queue feeds the fulfilment service: every order, payment and
shipping update passes through it. One consumer group processes up to 150
messages per second; daytime traffic is quiet, about 2 messages per second.
The promise to the business is that every event is processed within 15
minutes (late events mean warehouse pick lists and customer emails are late).

The alert rule was "page when the queue holds more than 10,000 messages".
Every night at 02:00 a planned reconciliation job publishes 60,000 messages
at once. In the one-day simulation in the tests, the rule paged at **6**
consecutive checks (02:00 to 02:05) every night, although the batch drained in
about 400 seconds and no message waited anywhere near 15 minutes. On-call
learned to acknowledge it half asleep.

Then at 14:00 the consumer hung (a deadlocked worker thread kept its
connection open, so the broker never rebalanced). At 2 messages per second
the queue needed 5,000 seconds to pass 10,000, and the first page came **84
minutes** after the consumer stopped. By then the oldest orders were well
past the 15-minute promise.

## Root cause
Queue depth measures volume, not delay. Whether 10,000 messages is a problem
depends on how fast they are being drained: a large batch with a healthy
consumer clears in minutes, while a small backlog behind a stopped consumer
never clears. One fixed depth threshold is too low for the busy night and too
high for the quiet afternoon at the same time.

## Solution
Alert on what the promise is about: **the age of the oldest unprocessed
message** (`oldest_message_age_alert`), paging when it exceeds the 15-minute
SLO.

- During the nightly batch the oldest message never gets older than about 400
  seconds, so the alert stays silent (**0** pages in the simulated day).
- When the consumer stops, the oldest message ages one second per second no
  matter how little traffic there is. The alert pages **960 seconds** (16
  minutes) after the consumer sticks: the 900-second SLO plus the gap to the
  next once-a-minute evaluation. At that moment the backlog is under 2,000
  messages, far below the old threshold.
- `estimated_drain_seconds` (depth divided by the observed consume rate) is a
  useful dashboard companion: it becomes infinite when nothing is consumed.

Most brokers expose this directly: SQS `ApproximateAgeOfOldestMessage`, or
consumer-group lag measured in time rather than offsets for Kafka-style logs.

## Trade-offs
- The age alert fires only after the SLO is already being missed. To get a
  warning before that, add a lower warning threshold (for example 5 minutes)
  or alert when the estimated drain time exceeds the remaining budget.
- A consume rate of zero cannot tell "stuck" from "idle" on a quiet queue;
  the oldest-message age can (an idle queue is empty and has age 0), which is
  why age, not rate, is the paging signal.
- Retried or delayed messages (visibility timeouts, scheduled delivery) make
  the oldest message look older than it is. Measure age from when the message
  became visible, or exclude intentionally delayed messages.
- Depth is still worth a separate, much higher capacity alert (memory or disk
  on the broker), just not as the signal that customers are waiting.

## Run
```bash
python -m unittest -v test_solution.py
```
