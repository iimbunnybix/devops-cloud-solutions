import unittest

from solution import (MAX_REPORT_AGE_SECONDS, MAX_WORKERS, MIN_WORKERS, QueueReport,
                      current_queue_length, desired_workers, naive_desired_workers)

QUEUE_LENGTH = 600
NOW = 1_000.0


def reports_from(worker_count: int, queue_length: int = QUEUE_LENGTH) -> list[QueueReport]:
    """Every worker reports the length of the same shared queue."""
    return [QueueReport(f"worker-{number}", queue_length, NOW) for number in range(worker_count)]


def naive_scaling_history(start_workers: int, rounds: int) -> list[int]:
    """Number of workers after each autoscaler run while the queue stays the same."""
    history = [start_workers]
    for _ in range(rounds):
        history.append(naive_desired_workers(reports_from(history[-1])))
    return history


def fixed_scaling_history(start_workers: int, rounds: int) -> list[int]:
    history = [start_workers]
    for _ in range(rounds):
        history.append(desired_workers(reports_from(history[-1]), NOW, history[-1]))
    return history


class ReproduceProblem(unittest.TestCase):
    def test_workers_multiply_until_the_maximum(self):
        self.assertEqual(naive_scaling_history(start_workers=2, rounds=4), [2, 12, 72, 100, 100])

    def test_small_queue_cannot_scale_down_again(self):
        # 100 workers report 150 waiting jobs each, which adds up to 15,000.
        self.assertEqual(naive_desired_workers(reports_from(MAX_WORKERS, queue_length=150)), MAX_WORKERS)


class FixSharedQueue(unittest.TestCase):
    def test_worker_count_reaches_the_right_value_and_stays(self):
        self.assertEqual(fixed_scaling_history(start_workers=2, rounds=4), [2, 6, 6, 6, 6])

    def test_small_queue_scales_down(self):
        reports = reports_from(MAX_WORKERS, queue_length=150)
        self.assertEqual(desired_workers(reports, NOW, MAX_WORKERS), 2)

    def test_empty_queue_keeps_the_minimum(self):
        self.assertEqual(desired_workers(reports_from(6, queue_length=0), NOW, 6), MIN_WORKERS)

    def test_huge_queue_stops_at_the_maximum(self):
        self.assertEqual(desired_workers(reports_from(2, queue_length=1_000_000), NOW, 2), MAX_WORKERS)

    def test_slightly_different_reports_use_the_largest(self):
        reports = [QueueReport("worker-a", 590, NOW), QueueReport("worker-b", 610, NOW)]
        self.assertEqual(current_queue_length(reports, NOW), 610)


class FixOldReports(unittest.TestCase):
    def test_report_of_a_stopped_worker_is_ignored(self):
        old_report = QueueReport("stopped", 9_000, NOW - MAX_REPORT_AGE_SECONDS - 1)
        self.assertEqual(desired_workers([old_report] + reports_from(2), NOW, 2), 6)

    def test_missing_reports_change_nothing(self):
        self.assertEqual(desired_workers([], NOW, current_workers=8), 8)


if __name__ == "__main__":
    unittest.main()
