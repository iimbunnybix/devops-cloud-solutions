import unittest

from solution import (MultilineAggregator, count_level, exception_name, naive_events,
                      start_line_level)

HEADER_TIME = "2026-11-30 10:00:01,123"


def python_traceback(frames: int = 14, order: int = 1) -> list[str]:
    """A logged Python exception: header, Traceback, 2 lines per frame, exception."""
    lines = [f"{HEADER_TIME} ERROR checkout failed for order {order}",
             "Traceback (most recent call last):"]
    for depth in range(frames):
        lines.append(f'  File "/app/payments/step{depth}.py", line {10 + depth}, in step{depth}')
        lines.append(f"    step{depth + 1}(order)")
    lines.append("ValueError: card declined")
    return lines


def java_stack_trace() -> list[str]:
    """A logback ERROR with a cause chain."""
    lines = [f"{HEADER_TIME} ERROR [http-nio-8080-exec-3] c.shop.OrderController - order failed",
             "java.lang.IllegalStateException: inventory unavailable"]
    for depth in range(5):
        lines.append(f"\tat com.shop.Inventory.reserve{depth}(Inventory.java:{40 + depth})")
    lines.append("Caused by: java.net.SocketTimeoutException: Read timed out")
    lines.append("\tat java.net.SocketInputStream.read(SocketInputStream.java:150)")
    lines.append("\t... 5 more")
    return lines


def info(message: str) -> str:
    return f"{HEADER_TIME} INFO {message}"


class FakeClock:
    """Hands out increasing timestamps, 10 ms per line, like a fast log stream."""

    def __init__(self) -> None:
        self.now = 0.0

    def tick(self, seconds: float = 0.01) -> float:
        self.now += seconds
        return self.now


def aggregate(lines, aggregator=None):
    """Feed every line on a fake clock and close at the end."""
    aggregator = aggregator or MultilineAggregator()
    clock = FakeClock()
    events = []
    for line in lines:
        events.extend(aggregator.feed(line, clock.tick()))
    events.extend(aggregator.close())
    return events


class ReproduceProblem(unittest.TestCase):
    def test_one_python_traceback_counts_as_31_error_events(self):
        self.assertEqual(count_level(naive_events(python_traceback()), "ERROR"), 31)

    def test_exception_line_is_indexed_apart_from_its_header(self):
        events = naive_events(python_traceback())
        self.assertEqual(events[-1].message, "ValueError: card declined")
        self.assertIsNone(exception_name(events[0]))

    def test_java_trace_counts_as_ten_error_events(self):
        self.assertEqual(count_level(naive_events(java_stack_trace()), "ERROR"), 10)


class FixMultilineAggregation(unittest.TestCase):
    def test_python_traceback_becomes_one_error_event(self):
        events = aggregate(python_traceback())
        self.assertEqual(len(events), 1)
        self.assertEqual(len(events[0].lines), 31)

    def test_java_trace_with_cause_becomes_one_event(self):
        events = aggregate(java_stack_trace())
        self.assertEqual(len(events), 1)
        self.assertIn("Caused by: java.net.SocketTimeoutException", events[0].message)

    def test_exception_is_grouped_with_its_header(self):
        events = aggregate(python_traceback())
        self.assertEqual(exception_name(events[0]), "ValueError")

    def test_interleaved_normal_lines_stay_separate_events(self):
        lines = [info("GET /cart 200")] + python_traceback() + [info("GET /cart 200")]
        lines += java_stack_trace() + [info("GET /health 200")]
        events = aggregate(lines)
        levels = [event.level for event in events]
        self.assertEqual(levels, ["INFO", "ERROR", "INFO", "ERROR", "INFO"])

    def test_alert_count_matches_real_errors(self):
        lines = []
        for order in range(10):
            lines.append(info(f"order {order} received"))
            lines.extend(python_traceback(order=order))
        self.assertEqual(count_level(naive_events(lines), "ERROR"), 310)
        self.assertEqual(count_level(aggregate(lines), "ERROR"), 10)

    def test_header_line_completes_the_previous_event(self):
        aggregator = MultilineAggregator()
        for line in python_traceback():
            self.assertEqual(aggregator.feed(line, 1.0), [])
        finished = aggregator.feed(info("next"), 1.0)
        self.assertEqual(len(finished), 1)

    def test_bracketed_and_iso_timestamps_start_events(self):
        self.assertEqual(start_line_level("2026-11-30T10:00:01.5Z [WARN] slow"), "WARN")
        self.assertIsNone(start_line_level("  File \"x.py\", line 1"))


class FixIdleFlush(unittest.TestCase):
    def test_trace_at_end_of_stream_is_held_until_the_idle_timeout(self):
        aggregator = MultilineAggregator(idle_timeout=2.0)
        for line in python_traceback():
            aggregator.feed(line, 10.0)
        self.assertEqual(aggregator.poll(11.9), [])
        flushed = aggregator.poll(12.0)
        self.assertEqual(len(flushed), 1)
        self.assertEqual(len(flushed[0].lines), 31)

    def test_nothing_is_flushed_twice(self):
        aggregator = MultilineAggregator(idle_timeout=2.0)
        aggregator.feed(info("last line"), 0.0)
        aggregator.poll(5.0)
        self.assertEqual(aggregator.poll(10.0), [])

    def test_line_after_a_long_pause_flushes_the_old_event_first(self):
        aggregator = MultilineAggregator(idle_timeout=2.0)
        aggregator.feed(info("before pause"), 0.0)
        finished = aggregator.feed("  indented line after 30 s", 30.0)
        self.assertEqual(finished[0].message, info("before pause"))
        self.assertEqual(aggregator.close()[0].level, "UNKNOWN")


class FixCaps(unittest.TestCase):
    def test_line_cap_keeps_the_head_and_counts_dropped_lines(self):
        events = aggregate(python_traceback(frames=200), MultilineAggregator(max_lines=50))
        self.assertEqual(len(events), 1)
        self.assertEqual(len(events[0].lines), 50)
        self.assertEqual(events[0].dropped_lines, 403 - 50)  # 2 + 2 * 200 + 1 lines
        self.assertTrue(events[0].truncated)

    def test_byte_cap_is_never_exceeded(self):
        events = aggregate(python_traceback(frames=200), MultilineAggregator(max_bytes=1000))
        self.assertLessEqual(len(events[0].message.encode("utf-8")), 1000)
        self.assertTrue(events[0].truncated)

    def test_oversized_header_is_cut_to_the_byte_cap(self):
        events = aggregate([info("x" * 5000)], MultilineAggregator(max_bytes=100))
        self.assertEqual(len(events[0].message.encode("utf-8")), 100)
        self.assertTrue(events[0].truncated)

    def test_cut_does_not_split_a_multibyte_character(self):
        events = aggregate([info("é" * 100)], MultilineAggregator(max_bytes=50))
        events[0].message.encode("utf-8")  # would raise on a broken character
        self.assertLessEqual(len(events[0].message.encode("utf-8")), 50)

    def test_small_trace_is_not_marked_truncated(self):
        self.assertFalse(aggregate(java_stack_trace())[0].truncated)


class InputValidation(unittest.TestCase):
    def test_orphan_continuation_at_stream_start_is_kept(self):
        events = aggregate(["  File \"x.py\", line 1, in f", "ValueError: boom"])
        self.assertEqual((len(events), events[0].level), (1, "UNKNOWN"))

    def test_trailing_newlines_are_removed(self):
        self.assertEqual(aggregate([info("hi") + "\r\n"])[0].message, info("hi"))

    def test_empty_stream_produces_no_events(self):
        self.assertEqual(aggregate([]), [])

    def test_non_string_line_is_rejected(self):
        with self.assertRaises(TypeError):
            MultilineAggregator().feed(b"bytes", 0.0)

    def test_nan_clock_is_rejected(self):
        with self.assertRaises(ValueError):
            MultilineAggregator().feed(info("x"), float("nan"))

    def test_non_positive_timeout_is_rejected(self):
        with self.assertRaises(ValueError):
            MultilineAggregator(idle_timeout=0)


if __name__ == "__main__":
    unittest.main()
