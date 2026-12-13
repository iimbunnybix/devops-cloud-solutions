import unittest

from solution import (KILLED, LOCK_PATH, MAX_RUNTIME_SECONDS, RAN, SKIPPED, FakeHost, lock_content,
                      naive_run, nights_with_invoices, safe_run)

NIGHTS = 30
OOM_NIGHT = 2


def do_nothing() -> None:
    """Stand-in for the invoicing work."""


def host_with_lock_from_live_run() -> FakeHost:
    """A host where another run is genuinely still in progress."""
    host = FakeHost("batch-1")
    pid = host.start_process()
    host.files[LOCK_PATH] = lock_content(host, pid)
    return host


class ReproduceProblem(unittest.TestCase):
    def test_lock_file_survives_an_oom_kill(self):
        host = FakeHost("batch-1")
        self.assertEqual(naive_run(host, do_nothing, killed=True), KILLED)
        self.assertIn(LOCK_PATH, host.files)

    def test_every_run_after_the_kill_is_skipped(self):
        host = FakeHost("batch-1")
        naive_run(host, do_nothing, killed=True)
        self.assertEqual(naive_run(host, do_nothing), SKIPPED)

    def test_one_kill_leaves_only_2_of_30_nights_with_invoices(self):
        self.assertEqual(nights_with_invoices(naive_run, NIGHTS, OOM_NIGHT), 2)


class FixStaleLockRecovery(unittest.TestCase):
    def test_next_run_after_a_kill_takes_over_the_lock(self):
        host = FakeHost("batch-1")
        safe_run(host, do_nothing, killed=True)
        self.assertEqual(safe_run(host, do_nothing).outcome, RAN)

    def test_only_the_killed_night_is_missed(self):
        self.assertEqual(nights_with_invoices(safe_run, NIGHTS, OOM_NIGHT), NIGHTS - 1)

    def test_lock_of_a_live_run_is_respected(self):
        host = host_with_lock_from_live_run()
        self.assertEqual(safe_run(host, do_nothing).outcome, SKIPPED)

    def test_skipped_run_exits_non_zero(self):
        host = host_with_lock_from_live_run()
        self.assertNotEqual(safe_run(host, do_nothing).exit_code, 0)

    def test_lock_older_than_max_runtime_is_stale_even_if_pid_is_alive(self):
        host = host_with_lock_from_live_run()
        host.now = MAX_RUNTIME_SECONDS + 1
        self.assertEqual(safe_run(host, do_nothing).outcome, RAN)

    def test_lock_from_another_host_is_kept_while_young(self):
        other = FakeHost("batch-2")
        host = FakeHost("batch-1")
        host.files[LOCK_PATH] = lock_content(other, 4242)
        self.assertEqual(safe_run(host, do_nothing).outcome, SKIPPED)

    def test_unreadable_lock_is_not_removed(self):
        host = FakeHost("batch-1")
        host.files[LOCK_PATH] = "locked"
        self.assertEqual(safe_run(host, do_nothing).outcome, SKIPPED)
        self.assertEqual(host.files[LOCK_PATH], "locked")

    def test_successful_run_removes_its_lock(self):
        host = FakeHost("batch-1")
        safe_run(host, do_nothing)
        self.assertNotIn(LOCK_PATH, host.files)


if __name__ == "__main__":
    unittest.main()
