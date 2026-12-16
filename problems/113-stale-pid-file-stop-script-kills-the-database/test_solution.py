import tempfile
import unittest
from pathlib import Path

from solution import (
    Host,
    StopResult,
    naive_stop,
    naive_write_pid_file,
    read_pid_file,
    stop,
    write_pid_file,
)

REUSED_PID = 812
BEFORE_REBOOT = 1_800_000_000
AFTER_REBOOT = BEFORE_REBOOT + 86_400


class PidFileTestCase(unittest.TestCase):
    """Gives every test an empty host and a path for the PID file."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pid_file = Path(folder.name) / "report-service.pid"
        self.host = Host()

    def reboot_and_give_the_pid_to_the_database(self) -> None:
        self.host.reboot()
        self.host.start(REUSED_PID, "database", AFTER_REBOOT)


class ReproduceProblem(PidFileTestCase):
    def test_stopping_the_report_service_kills_the_database(self):
        process = self.host.start(REUSED_PID, "report-service", BEFORE_REBOOT)
        naive_write_pid_file(self.pid_file, process)
        self.reboot_and_give_the_pid_to_the_database()
        self.assertEqual(naive_stop(self.pid_file, self.host), StopResult.STOPPED)
        self.assertEqual(self.host.running_names(), [])


class FixStop(PidFileTestCase):
    def start_report_service(self, started_at: int = BEFORE_REBOOT) -> None:
        write_pid_file(self.pid_file, self.host.start(REUSED_PID, "report-service", started_at))

    def test_database_with_the_reused_pid_survives(self):
        self.start_report_service()
        self.reboot_and_give_the_pid_to_the_database()
        self.assertEqual(stop(self.pid_file, self.host), StopResult.NOT_RUNNING)
        self.assertEqual(self.host.running_names(), ["database"])

    def test_our_own_running_service_is_stopped(self):
        self.host.start(1, "init", BEFORE_REBOOT)
        self.start_report_service()
        self.assertEqual(stop(self.pid_file, self.host), StopResult.STOPPED)
        self.assertEqual(self.host.running_names(), ["init"])

    def test_stale_file_is_removed(self):
        self.start_report_service()
        self.reboot_and_give_the_pid_to_the_database()
        stop(self.pid_file, self.host)
        self.assertFalse(self.pid_file.exists())

    def test_another_copy_of_the_same_program_is_not_killed(self):
        self.start_report_service()
        self.host.reboot()
        # Same name and same number, but not the process that wrote this file.
        self.host.start(REUSED_PID, "report-service", AFTER_REBOOT)
        self.assertEqual(stop(self.pid_file, self.host), StopResult.NOT_RUNNING)
        self.assertEqual(self.host.running_names(), ["report-service"])

    def test_stopping_twice_is_harmless(self):
        self.start_report_service()
        stop(self.pid_file, self.host)
        self.assertEqual(stop(self.pid_file, self.host), StopResult.NOT_RUNNING)

    def test_crashed_service_is_reported_as_not_running(self):
        self.start_report_service()
        self.host.kill(REUSED_PID)
        self.assertEqual(stop(self.pid_file, self.host), StopResult.NOT_RUNNING)


class FixReadPidFile(PidFileTestCase):
    def test_file_round_trips(self):
        write_pid_file(self.pid_file, self.host.start(7, "x", 99))
        self.assertEqual(read_pid_file(self.pid_file), (7, 99))

    def test_old_damaged_and_empty_files_do_not_identify_a_process(self):
        for text in ("812", "", "{", "[]", '{"pid": 812}', '{"pid": null, "started_at": 1}'):
            with self.subTest(text=text):
                self.pid_file.write_text(text, encoding="utf-8")
                self.assertIsNone(read_pid_file(self.pid_file))

    def test_process_named_in_an_old_format_file_is_left_alone(self):
        self.host.start(REUSED_PID, "database", AFTER_REBOOT)
        self.pid_file.write_text(str(REUSED_PID), encoding="utf-8")
        stop(self.pid_file, self.host)
        self.assertEqual(self.host.running_names(), ["database"])


if __name__ == "__main__":
    unittest.main()
