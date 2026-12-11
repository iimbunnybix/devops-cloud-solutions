import unittest

from solution import (GRACE_SECONDS, PID1_APP, PID1_SHELL_WRAPPER, PID1_TINY_INIT,
                      app_receives_sigterm, forwards_signals, simulate_stop)

IN_FLIGHT_AT_STOP = [1, 2, 3]   # seconds left on each request when stop begins


class ReproduceProblem(unittest.TestCase):
    def test_shell_wrapper_does_not_pass_sigterm_to_the_app(self):
        self.assertFalse(app_receives_sigterm(PID1_SHELL_WRAPPER))

    def test_stop_waits_the_full_grace_period_then_kills(self):
        report = simulate_stop(PID1_SHELL_WRAPPER, IN_FLIGHT_AT_STOP)
        self.assertEqual(report.seconds_to_exit, GRACE_SECONDS)
        self.assertTrue(report.killed)

    def test_requests_in_flight_at_kill_time_are_dropped(self):
        report = simulate_stop(PID1_SHELL_WRAPPER, IN_FLIGHT_AT_STOP)
        self.assertEqual(report.dropped_requests, 2)


class FixSignalDelivery(unittest.TestCase):
    def test_app_as_pid1_drains_and_exits_quickly(self):
        report = simulate_stop(PID1_APP, IN_FLIGHT_AT_STOP)
        self.assertEqual(report.seconds_to_exit, 3)
        self.assertFalse(report.killed)
        self.assertEqual(report.dropped_requests, 0)
        self.assertEqual(report.completed_requests, 3)

    def test_tiny_init_forwards_the_signal(self):
        report = simulate_stop(PID1_TINY_INIT, IN_FLIGHT_AT_STOP)
        self.assertFalse(report.killed)

    def test_idle_app_exits_immediately(self):
        self.assertEqual(simulate_stop(PID1_APP, []).seconds_to_exit, 1)

    def test_request_longer_than_grace_is_still_killed(self):
        report = simulate_stop(PID1_APP, [GRACE_SECONDS + 5])
        self.assertTrue(report.killed)
        self.assertEqual(report.dropped_requests, 1)


class FixDockerfileCheck(unittest.TestCase):
    def test_shell_form_cmd_is_flagged(self):
        self.assertFalse(forwards_signals("CMD python server.py"))

    def test_sh_dash_c_without_exec_is_flagged(self):
        self.assertFalse(forwards_signals('ENTRYPOINT ["sh", "-c", "migrate && python server.py"]'))

    def test_exec_form_passes(self):
        self.assertTrue(forwards_signals('CMD ["python", "server.py"]'))

    def test_wrapper_that_execs_the_app_passes(self):
        self.assertTrue(forwards_signals('ENTRYPOINT ["/bin/sh", "-c", "exec python server.py"]'))

    def test_shell_form_with_exec_passes(self):
        self.assertTrue(forwards_signals("CMD exec python server.py"))

    def test_tini_entrypoint_passes(self):
        self.assertTrue(forwards_signals('ENTRYPOINT ["/sbin/tini", "--", "python", "server.py"]'))


if __name__ == "__main__":
    unittest.main()
