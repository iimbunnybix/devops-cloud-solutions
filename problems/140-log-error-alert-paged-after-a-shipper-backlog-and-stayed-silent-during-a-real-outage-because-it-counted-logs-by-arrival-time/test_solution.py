import unittest

from solution import (LOGS_DELAYED, OUTAGE, EventTimeAlerter, LogLine, event_time_pages,
                      naive_pages)

MINUTE = 60
LINES_PER_MINUTE = 100
NORMAL_ERRORS_PER_MINUTE = 5
OUTAGE_ERRORS_PER_MINUTE = 80
NORMAL_SHIPPING_DELAY = 10
RUN_MINUTES = 120
BACKLOG_START_MINUTE = 60
BACKLOG_END_MINUTE = 80


def build_logs(outage_minutes: range = range(0), backlog: bool = True) -> list[LogLine]:
    """Two hours of logs; minutes 60-79 stuck in the shipper until minute 80 if backlog."""
    lines = []
    for minute in range(RUN_MINUTES):
        errors = OUTAGE_ERRORS_PER_MINUTE if minute in outage_minutes else NORMAL_ERRORS_PER_MINUTE
        for index in range(LINES_PER_MINUTE):
            event_time = minute * MINUTE + index * MINUTE / LINES_PER_MINUTE
            ingest_time = event_time + NORMAL_SHIPPING_DELAY
            if backlog and BACKLOG_START_MINUTE <= minute < BACKLOG_END_MINUTE:
                ingest_time = BACKLOG_END_MINUTE * MINUTE + NORMAL_SHIPPING_DELAY
            lines.append(LogLine(event_time, ingest_time, is_error=index < errors))
    return lines


def run_naive(lines):
    return naive_pages(lines, 0, RUN_MINUTES * MINUTE)


def run_fixed(lines):
    return event_time_pages(lines, 0, RUN_MINUTES * MINUTE)


def of_kind(events, kind):
    return [event for event in events if event.kind == kind]


class ReproduceProblem(unittest.TestCase):
    def test_backlog_of_normal_errors_pages_as_an_outage(self):
        pages = run_naive(build_logs())
        self.assertEqual([page.raised_at for page in pages], [81 * MINUTE])

    def test_outage_during_backlog_is_silent_while_it_happens(self):
        pages = run_naive(build_logs(outage_minutes=range(65, 70)))
        self.assertTrue(all(page.raised_at >= 81 * MINUTE for page in pages))

    def test_real_outage_page_looks_the_same_as_the_false_one(self):
        false_alarm = run_naive(build_logs())
        real_outage = run_naive(build_logs(outage_minutes=range(65, 70)))
        self.assertEqual([p.raised_at for p in false_alarm], [p.raised_at for p in real_outage])


class FixEventTimeBuckets(unittest.TestCase):
    def test_backlog_of_normal_errors_does_not_page_an_outage(self):
        events = run_fixed(build_logs())
        self.assertEqual(of_kind(events, OUTAGE), [])

    def test_backlog_raises_logs_delayed_once_two_minutes_in(self):
        events = run_fixed(build_logs())
        delayed = of_kind(events, LOGS_DELAYED)
        self.assertEqual([event.raised_at for event in delayed], [62 * MINUTE])

    def test_outage_during_backlog_pages_for_the_right_minutes(self):
        events = run_fixed(build_logs(outage_minutes=range(65, 70)))
        self.assertEqual([event.minute for event in of_kind(events, OUTAGE)], [65, 66, 67, 68, 69])

    def test_outage_without_backlog_pages_four_minutes_after_the_minute_starts(self):
        events = run_fixed(build_logs(outage_minutes=range(30, 35), backlog=False))
        first = of_kind(events, OUTAGE)[0]
        self.assertEqual(first.minute, 30)
        self.assertEqual(first.raised_at, 34 * MINUTE)

    def test_normal_traffic_without_backlog_never_pages(self):
        self.assertEqual(run_fixed(build_logs(backlog=False)), [])


class FixEdgeCases(unittest.TestCase):
    def test_no_logs_at_all_counts_as_delayed(self):
        events = event_time_pages([], 0, 5 * MINUTE)
        self.assertEqual([event.kind for event in events], [LOGS_DELAYED])

    def test_line_for_an_already_judged_minute_is_counted_as_too_late(self):
        alerter = EventTimeAlerter(first_minute=0)
        alerter.receive(LogLine(10 * MINUTE, 10 * MINUTE, is_error=False))
        alerter.evaluate(10 * MINUTE)
        alerter.receive(LogLine(1 * MINUTE, 10 * MINUTE, is_error=True))
        self.assertEqual(alerter.too_late_lines, 1)

    def test_minute_is_not_judged_before_the_watermark_passes_it(self):
        alerter = EventTimeAlerter(first_minute=0)
        for second in range(51):
            alerter.receive(LogLine(second, second, is_error=True))
        alerter.receive(LogLine(150, 150, is_error=False))
        self.assertEqual(of_kind(alerter.evaluate(150), OUTAGE), [])
        alerter.receive(LogLine(180, 180, is_error=False))
        self.assertEqual(len(of_kind(alerter.evaluate(180), OUTAGE)), 1)


if __name__ == "__main__":
    unittest.main()
