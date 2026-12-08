import unittest

from solution import (DEPTH_THRESHOLD, MAX_MESSAGE_AGE_S, WorkQueue,
                      estimated_drain_seconds, naive_depth_alert,
                      oldest_message_age_alert)

HOUR = 3600
DAY = 24 * HOUR
BACKGROUND_PER_S = 2            # quiet steady traffic all day
CONSUMER_CAPACITY_PER_S = 150   # messages the consumer can process per second
NIGHTLY_BATCH_AT = 2 * HOUR     # planned job publishes at 02:00
NIGHTLY_BATCH_SIZE = 60_000
STUCK_AT = 14 * HOUR            # consumer hangs at 14:00 in the stuck scenario
CHECK_EVERY_S = 60


def simulate_day(alert, consumer_stuck_at: int | None = None) -> list[int]:
    """Run one day second by second and return the times the alert paged.

    The alert rule is evaluated once a minute like a real rule engine.
    """
    queue = WorkQueue()
    pages = []
    for now in range(DAY):
        queue.publish(now, BACKGROUND_PER_S)
        if now == NIGHTLY_BATCH_AT:
            queue.publish(now, NIGHTLY_BATCH_SIZE)
        consumer_healthy = consumer_stuck_at is None or now < consumer_stuck_at
        if consumer_healthy:
            queue.consume(CONSUMER_CAPACITY_PER_S)
        if now % CHECK_EVERY_S == 0 and alert(queue, float(now)):
            pages.append(now)
    return pages


def pages_between(pages: list[int], start: int, end: int) -> list[int]:
    return [page for page in pages if start <= page < end]


class ReproduceProblem(unittest.TestCase):
    def test_depth_alert_pages_during_the_planned_nightly_batch(self):
        pages = simulate_day(naive_depth_alert)
        nightly = pages_between(pages, NIGHTLY_BATCH_AT, NIGHTLY_BATCH_AT + HOUR)
        self.assertEqual(len(nightly), 6)

    def test_nightly_batch_never_breaks_the_latency_slo(self):
        queue = WorkQueue()
        queue.publish(0, NIGHTLY_BATCH_SIZE)
        worst_age = 0.0
        now = 0
        while queue.depth():
            worst_age = max(worst_age, queue.oldest_age(now))
            queue.consume(CONSUMER_CAPACITY_PER_S)
            now += 1
        self.assertEqual(now, 400)
        self.assertLess(worst_age, MAX_MESSAGE_AGE_S)

    def test_depth_alert_takes_84_minutes_to_notice_a_stuck_consumer(self):
        pages = simulate_day(naive_depth_alert, consumer_stuck_at=STUCK_AT)
        first_page_after_stuck = pages_between(pages, STUCK_AT, DAY)[0]
        self.assertEqual(first_page_after_stuck - STUCK_AT, 5040)


class FixOldestMessageAge(unittest.TestCase):
    def test_age_alert_stays_quiet_during_the_nightly_batch(self):
        self.assertEqual(simulate_day(oldest_message_age_alert), [])

    def test_age_alert_pages_about_15_minutes_after_consumer_sticks(self):
        pages = simulate_day(oldest_message_age_alert, consumer_stuck_at=STUCK_AT)
        first_page = pages[0]
        self.assertGreater(first_page - STUCK_AT, MAX_MESSAGE_AGE_S)
        self.assertLessEqual(first_page - STUCK_AT, MAX_MESSAGE_AGE_S + CHECK_EVERY_S)

    def test_age_alert_keeps_paging_while_consumer_stays_stuck(self):
        pages = simulate_day(oldest_message_age_alert, consumer_stuck_at=STUCK_AT)
        self.assertEqual(pages[-1], DAY - CHECK_EVERY_S)

    def test_stuck_consumer_backlog_is_far_below_depth_threshold_when_age_alert_fires(self):
        queue = WorkQueue()
        for now in range(MAX_MESSAGE_AGE_S + 2):
            queue.publish(now, BACKGROUND_PER_S)
        self.assertTrue(oldest_message_age_alert(queue, MAX_MESSAGE_AGE_S + 1))
        self.assertLess(queue.depth(), DEPTH_THRESHOLD)


class EdgeCases(unittest.TestCase):
    def test_empty_queue_has_age_zero_and_does_not_alert(self):
        queue = WorkQueue()
        self.assertEqual(queue.oldest_age(1000.0), 0.0)
        self.assertFalse(oldest_message_age_alert(queue, 1000.0))

    def test_message_exactly_at_the_slo_does_not_alert(self):
        queue = WorkQueue()
        queue.publish(0, 1)
        self.assertFalse(oldest_message_age_alert(queue, float(MAX_MESSAGE_AGE_S)))
        self.assertTrue(oldest_message_age_alert(queue, MAX_MESSAGE_AGE_S + 1.0))

    def test_age_follows_the_front_of_the_queue_after_consuming(self):
        queue = WorkQueue()
        queue.publish(0, 3)
        queue.publish(100, 3)
        queue.consume(3)
        self.assertEqual(queue.oldest_age(150.0), 50.0)

    def test_drain_estimate_uses_consume_rate(self):
        queue = WorkQueue()
        queue.publish(0, 600)
        self.assertEqual(estimated_drain_seconds(queue, 150.0), 4.0)

    def test_drain_estimate_is_infinite_when_nothing_is_consumed(self):
        queue = WorkQueue()
        queue.publish(0, 5)
        self.assertEqual(estimated_drain_seconds(queue, 0.0), float("inf"))

    def test_drain_estimate_of_empty_queue_is_zero(self):
        self.assertEqual(estimated_drain_seconds(WorkQueue(), 0.0), 0.0)


if __name__ == "__main__":
    unittest.main()
