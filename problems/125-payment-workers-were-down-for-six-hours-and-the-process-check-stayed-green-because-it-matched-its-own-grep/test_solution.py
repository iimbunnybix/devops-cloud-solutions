import unittest

from solution import (
    ProcessInfo,
    check_workers,
    find_workers,
    naive_count_running,
    program_name,
)

WORKER = "payment-worker"
EXPECTED_WORKERS = 4
CHECKER_PID = 900
INIT_PID = 1


def bystanders() -> list[ProcessInfo]:
    """Processes on the host that mention the worker but are not workers."""
    return [
        ProcessInfo(CHECKER_PID, INIT_PID, "/usr/local/bin/check-workers payment-worker"),
        ProcessInfo(901, CHECKER_PID, "ps -eo pid,ppid,args"),
        ProcessInfo(902, CHECKER_PID, "grep payment-worker"),
        ProcessInfo(310, 300, "vim /etc/payment-worker.conf"),
        ProcessInfo(320, 300, "tail -f /var/log/payment-worker.log"),
        ProcessInfo(330, INIT_PID, "/opt/billing/payment-worker-legacy --drain"),
    ]


def workers(count: int) -> list[ProcessInfo]:
    return [ProcessInfo(500 + index, INIT_PID, f"/opt/billing/payment-worker --queue q{index}")
            for index in range(count)]


class ReproduceProblem(unittest.TestCase):
    def test_check_finds_matches_when_every_worker_is_dead(self):
        self.assertEqual(naive_count_running(bystanders(), WORKER), 5)

    def test_the_grep_alone_keeps_the_check_green(self):
        only_the_check = [ProcessInfo(902, CHECKER_PID, "grep payment-worker")]
        self.assertGreater(naive_count_running(only_the_check, WORKER), 0)


class FixProgramMatching(unittest.TestCase):
    def test_no_workers_are_found_among_bystanders(self):
        self.assertEqual(find_workers(bystanders(), WORKER, CHECKER_PID), [])

    def test_every_real_worker_is_found(self):
        found = find_workers(bystanders() + workers(EXPECTED_WORKERS), WORKER, CHECKER_PID)
        self.assertEqual(len(found), EXPECTED_WORKERS)

    def test_similarly_named_program_does_not_match(self):
        self.assertEqual(program_name("/opt/billing/payment-worker-legacy --drain"),
                         "payment-worker-legacy")

    def test_script_run_by_an_interpreter_is_the_program(self):
        self.assertEqual(program_name("python3 -u /opt/billing/payment-worker --queue q1"),
                         WORKER)

    def test_bare_interpreter_is_its_own_program(self):
        self.assertEqual(program_name("python3 -i"), "python3")

    def test_empty_command_line_has_no_program(self):
        self.assertEqual(program_name(""), "")

    def test_broken_quoting_does_not_crash(self):
        self.assertEqual(program_name("/opt/billing/payment-worker --name 'unclosed"), WORKER)


class FixAlerting(unittest.TestCase):
    def test_all_workers_dead_raises_an_alert(self):
        self.assertEqual(check_workers(bystanders(), WORKER, EXPECTED_WORKERS, CHECKER_PID),
                         "payment-worker: 0 of 4 workers running")

    def test_one_missing_worker_raises_an_alert(self):
        processes = bystanders() + workers(EXPECTED_WORKERS - 1)
        self.assertEqual(check_workers(processes, WORKER, EXPECTED_WORKERS, CHECKER_PID),
                         "payment-worker: 3 of 4 workers running")

    def test_full_set_of_workers_is_healthy(self):
        processes = bystanders() + workers(EXPECTED_WORKERS)
        self.assertIsNone(check_workers(processes, WORKER, EXPECTED_WORKERS, CHECKER_PID))

    def test_expected_count_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            check_workers([], WORKER, 0, CHECKER_PID)


if __name__ == "__main__":
    unittest.main()
