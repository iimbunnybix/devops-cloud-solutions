import unittest

from solution import (HEARTBEAT_MAX_AGE_SECONDS, IDLE_POLL_SECONDS, FakeClock, Orchestrator,
                      QueueWorker, health, naive_health, run_shift)

THREE_HOURS = 3 * 3600
MALFORMED = None


def incident_jobs() -> list[float | None]:
    """100 normal 2-second jobs, one malformed message, then 5,000 more jobs."""
    return [2.0] * 100 + [MALFORMED] + [2.0] * 5000


def crashed_worker() -> tuple[QueueWorker, FakeClock]:
    clock = FakeClock()
    worker = QueueWorker(clock)
    worker.queue.extend([MALFORMED, 2.0])
    worker.step()
    return worker, clock


class ReproduceProblem(unittest.TestCase):
    def test_crashed_worker_still_passes_the_original_health_check(self):
        worker, _ = crashed_worker()
        self.assertFalse(worker.alive)
        self.assertTrue(naive_health(worker))

    def test_jobs_pile_up_for_hours_and_the_pod_is_never_restarted(self):
        remaining, restarts = run_shift(incident_jobs(), THREE_HOURS, use_heartbeat=False)
        self.assertEqual(remaining, 5000)
        self.assertEqual(restarts, 0)


class FixHeartbeatHealthCheck(unittest.TestCase):
    def test_crashed_worker_is_reported_unhealthy(self):
        worker, clock = crashed_worker()
        self.assertFalse(health(worker, clock.now))

    def test_pod_is_restarted_once_and_the_backlog_is_cleared(self):
        remaining, restarts = run_shift(incident_jobs(), THREE_HOURS, use_heartbeat=True)
        self.assertEqual(remaining, 0)
        self.assertEqual(restarts, 1)

    def test_hung_worker_with_old_heartbeat_is_unhealthy(self):
        clock = FakeClock()
        worker = QueueWorker(clock)
        clock.advance(HEARTBEAT_MAX_AGE_SECONDS + 1)
        self.assertFalse(health(worker, clock.now))


class FixEdgeCases(unittest.TestCase):
    def test_idle_worker_with_empty_queue_keeps_heartbeating(self):
        clock = FakeClock()
        worker = QueueWorker(clock)
        for _ in range(100):
            worker.step()
        self.assertEqual(clock.now, 100 * IDLE_POLL_SECONDS)
        self.assertTrue(health(worker, clock.now))

    def test_slow_job_under_the_threshold_stays_healthy(self):
        clock = FakeClock()
        worker = QueueWorker(clock)
        worker.queue.append(45.0)
        # Probe in the middle of the job: the heartbeat is 45 seconds old at most.
        self.assertTrue(health(worker, clock.now + 45.0))
        worker.step()
        self.assertTrue(health(worker, clock.now))

    def test_heartbeat_exactly_at_the_limit_is_still_healthy(self):
        clock = FakeClock()
        worker = QueueWorker(clock)
        self.assertTrue(health(worker, clock.now + HEARTBEAT_MAX_AGE_SECONDS))

    def test_quiet_night_causes_no_restarts(self):
        remaining, restarts = run_shift([], THREE_HOURS, use_heartbeat=True)
        self.assertEqual((remaining, restarts), (0, 0))


class OrchestratorBehaviour(unittest.TestCase):
    def test_restart_needs_three_failures_in_a_row(self):
        orchestrator = Orchestrator()
        results = [orchestrator.probe(False), orchestrator.probe(False), orchestrator.probe(False)]
        self.assertEqual(results, [False, False, True])

    def test_one_healthy_probe_resets_the_failure_count(self):
        orchestrator = Orchestrator()
        orchestrator.probe(False)
        orchestrator.probe(False)
        orchestrator.probe(True)
        self.assertFalse(orchestrator.probe(False))


if __name__ == "__main__":
    unittest.main()
