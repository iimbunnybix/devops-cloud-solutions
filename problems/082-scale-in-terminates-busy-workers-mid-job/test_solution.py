import unittest

from solution import (DRAIN_TIMEOUT_SECONDS, Job, Worker, assignable_workers,
                      choose_workers_to_remove, lost_jobs, naive_scale_in, ready_to_terminate,
                      start_draining)

MINUTE = 60.0


def evening_fleet() -> list[Worker]:
    """Six workers at 18:00 (t=0). The two newest just took 20-minute jobs."""
    return [
        Worker("w1", launched_at=-600 * MINUTE),
        Worker("w2", launched_at=-500 * MINUTE, jobs=[Job("j-a", 2 * MINUTE)]),
        Worker("w3", launched_at=-400 * MINUTE),
        Worker("w4", launched_at=-300 * MINUTE, jobs=[Job("j-b", 15 * MINUTE)]),
        Worker("w5", launched_at=-10 * MINUTE, jobs=[Job("j-c", 20 * MINUTE)]),
        Worker("w6", launched_at=-5 * MINUTE, jobs=[Job("j-d", 20 * MINUTE)]),
    ]


def finish_jobs_before(workers, now):
    """Remove jobs that have ended by ``now``, like the workers would."""
    for worker in workers:
        worker.jobs = [job for job in worker.jobs if job.expected_end > now]


class ReproduceProblem(unittest.TestCase):
    def test_newest_first_scale_in_kills_fresh_long_jobs(self):
        fleet = evening_fleet()
        terminated = naive_scale_in(fleet, 2)
        self.assertEqual(terminated, ["w6", "w5"])
        self.assertEqual(lost_jobs(fleet, terminated), ["j-c", "j-d"])


class FixDrainBeforeTerminate(unittest.TestCase):
    def test_idle_workers_are_chosen_first(self):
        chosen = choose_workers_to_remove(evening_fleet(), 2)
        self.assertEqual([worker.worker_id for worker in chosen], ["w1", "w3"])

    def test_after_idle_ones_the_soonest_finishing_worker_is_chosen(self):
        chosen = choose_workers_to_remove(evening_fleet(), 3)
        self.assertEqual(chosen[-1].worker_id, "w2")

    def test_idle_workers_are_terminated_immediately_with_no_lost_jobs(self):
        fleet = evening_fleet()
        start_draining(fleet, 2, now=0)
        terminated = ready_to_terminate(fleet, now=0)
        self.assertEqual(terminated, ["w1", "w3"])
        self.assertEqual(lost_jobs(fleet, terminated), [])

    def test_busy_draining_worker_waits_for_its_job_to_finish(self):
        fleet = evening_fleet()
        start_draining(fleet, 3, now=0)
        self.assertNotIn("w2", ready_to_terminate(fleet, now=1 * MINUTE))
        finish_jobs_before(fleet, now=3 * MINUTE)
        self.assertIn("w2", ready_to_terminate(fleet, now=3 * MINUTE))

    def test_draining_worker_gets_no_new_jobs(self):
        fleet = evening_fleet()
        start_draining(fleet, 3, now=0)
        ids = [worker.worker_id for worker in assignable_workers(fleet)]
        self.assertEqual(ids, ["w4", "w5", "w6"])

    def test_stuck_job_is_abandoned_after_the_drain_timeout(self):
        fleet = [Worker("w1", 0, jobs=[Job("stuck", 10_000 * MINUTE)])]
        start_draining(fleet, 1, now=0)
        self.assertEqual(ready_to_terminate(fleet, now=DRAIN_TIMEOUT_SECONDS - 1), [])
        self.assertEqual(ready_to_terminate(fleet, now=DRAIN_TIMEOUT_SECONDS), ["w1"])

    def test_already_draining_workers_are_not_chosen_again(self):
        fleet = evening_fleet()
        first = start_draining(fleet, 2, now=0)
        second = start_draining(fleet, 2, now=0)
        self.assertEqual(set(first) & set(second), set())

    def test_asking_for_more_than_the_fleet_returns_every_worker(self):
        self.assertEqual(len(choose_workers_to_remove(evening_fleet(), 10)), 6)

    def test_negative_count_is_rejected(self):
        with self.assertRaises(ValueError):
            choose_workers_to_remove(evening_fleet(), -1)

    def test_non_draining_workers_are_never_terminated(self):
        self.assertEqual(ready_to_terminate(evening_fleet(), now=0), [])


if __name__ == "__main__":
    unittest.main()
