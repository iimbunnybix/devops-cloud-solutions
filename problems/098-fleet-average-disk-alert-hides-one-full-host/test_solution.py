import unittest

from solution import (DISK_FULL_PCT, DiskAlert, fleet_average,
                      failing_upload_share, hosts_over_threshold,
                      naive_fleet_average_alert, per_host_disk_alert)

HOST_COUNT = 20
BASELINE_PCT = 55.0
RUNAWAY_HOST = "upload-07"
RUNAWAY_START_PCT = 60.0
RUNAWAY_GROWTH_PCT_PER_MIN = 0.5   # a debug log left on fills the disk
SIMULATED_MINUTES = 180


def host_names() -> list[str]:
    return [f"upload-{index:02d}" for index in range(HOST_COUNT)]


def usage_at(minute: int) -> dict[str, float]:
    """Disk usage of every host at a given minute of the incident."""
    usage = {}
    for host in host_names():
        usage[host] = BASELINE_PCT
    runaway = RUNAWAY_START_PCT + RUNAWAY_GROWTH_PCT_PER_MIN * minute
    usage[RUNAWAY_HOST] = min(DISK_FULL_PCT, runaway)
    return usage


def first_minute(condition) -> int | None:
    """First simulated minute at which ``condition(usage)`` is true."""
    for minute in range(SIMULATED_MINUTES):
        if condition(usage_at(minute)):
            return minute
    return None


class ReproduceProblem(unittest.TestCase):
    def test_runaway_host_fills_its_disk_after_80_minutes(self):
        self.assertEqual(first_minute(lambda usage: failing_upload_share(usage) > 0), 80)

    def test_full_host_fails_five_percent_of_uploads(self):
        self.assertEqual(failing_upload_share(usage_at(120)), 0.05)

    def test_fleet_average_barely_moves_when_one_host_is_full(self):
        self.assertEqual(fleet_average(usage_at(120)), 57.25)

    def test_fleet_average_alert_never_fires(self):
        self.assertIsNone(first_minute(naive_fleet_average_alert))


class FixPerHostEvaluation(unittest.TestCase):
    def test_per_host_alert_fires_19_minutes_before_the_disk_is_full(self):
        fired = first_minute(lambda usage: per_host_disk_alert(usage) is not None)
        self.assertEqual(fired, 61)
        self.assertEqual(80 - fired, 19)

    def test_alert_names_the_full_host(self):
        alert = per_host_disk_alert(usage_at(120))
        self.assertEqual(alert, DiskAlert((RUNAWAY_HOST,), RUNAWAY_HOST, 100.0))

    def test_healthy_fleet_does_not_alert(self):
        self.assertIsNone(per_host_disk_alert(usage_at(0)))

    def test_many_full_hosts_produce_one_grouped_alert(self):
        usage = {host: 95.0 for host in host_names()}
        usage["upload-03"] = 99.0
        alert = per_host_disk_alert(usage)
        self.assertEqual(len(alert.hosts), HOST_COUNT)
        self.assertEqual(alert.worst_host, "upload-03")


class EdgeCases(unittest.TestCase):
    def test_usage_exactly_at_threshold_does_not_alert(self):
        self.assertIsNone(per_host_disk_alert({"a": 90.0}))

    def test_offenders_are_sorted_by_name(self):
        usage = {"web-b": 95.0, "web-a": 91.0, "web-c": 10.0}
        self.assertEqual(hosts_over_threshold(usage), ["web-a", "web-b"])

    def test_empty_fleet_has_no_alert_and_no_failures(self):
        self.assertIsNone(per_host_disk_alert({}))
        self.assertEqual(fleet_average({}), 0.0)
        self.assertEqual(failing_upload_share({}), 0.0)

    def test_naive_alert_does_fire_when_the_whole_fleet_is_full(self):
        self.assertTrue(naive_fleet_average_alert({host: 90.0 for host in host_names()}))


if __name__ == "__main__":
    unittest.main()
