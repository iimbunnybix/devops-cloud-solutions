import unittest

from solution import (MAX_SOURCE_LAG_SECONDS, RPO_SECONDS, SECONDS_PER_HOUR, SECONDS_PER_MINUTE,
                      DatabaseNode, backup_is_fresh, choose_backup_source, data_lost_on_restore,
                      naive_backup_is_fresh, naive_choose_source, replication_lag, take_backup)

BACKUP_DURATION = 10 * SECONDS_PER_MINUTE
REPLAY_STALLED_AT = 0.0                         # replica stops replaying at 00:00
FAILURE_TIME = 9 * SECONDS_PER_HOUR + 30 * SECONDS_PER_MINUTE   # primary disk dies 09:30
BACKUP_HOURS = range(1, 10)                     # hourly backups start 01:00 .. 09:00


def cluster_at(now: float, stalled_replica_first: bool = True) -> list[DatabaseNode]:
    """Primary, one replica stuck since 00:00, one healthy replica 2 s behind."""
    stalled = DatabaseNode("replica-a", REPLAY_STALLED_AT)
    healthy = DatabaseNode("replica-b", now - 2)
    primary = DatabaseNode("primary", now, is_primary=True)
    replicas = [stalled, healthy] if stalled_replica_first else [healthy, stalled]
    return [primary] + replicas


def run_hourly_backups(choose) -> list:
    """Run the backup job once per hour with the given source-selection rule."""
    backups = []
    for hour in BACKUP_HOURS:
        start = hour * SECONDS_PER_HOUR
        source = choose(cluster_at(start), start)
        backups.append(take_backup(source, start + BACKUP_DURATION))
    return backups


def naive_rule(nodes, now):
    return naive_choose_source(nodes)


class ReproduceProblem(unittest.TestCase):
    def setUp(self) -> None:
        self.latest = run_hourly_backups(naive_rule)[-1]

    def test_every_backup_comes_from_the_stalled_replica(self):
        self.assertEqual({b.source for b in run_hourly_backups(naive_rule)}, {"replica-a"})

    def test_job_based_check_says_the_latest_backup_is_fresh(self):
        self.assertTrue(naive_backup_is_fresh(self.latest, FAILURE_TIME))

    def test_restore_loses_nine_and_a_half_hours_of_orders(self):
        lost = data_lost_on_restore(self.latest, FAILURE_TIME)
        self.assertEqual(lost, 9.5 * SECONDS_PER_HOUR)


class FixFreshnessByDataAge(unittest.TestCase):
    def test_data_based_check_flags_the_stale_backup(self):
        latest = run_hourly_backups(naive_rule)[-1]
        self.assertFalse(backup_is_fresh(latest, FAILURE_TIME))

    def test_first_stale_backup_is_flagged_within_the_hour(self):
        first = run_hourly_backups(naive_rule)[0]
        check_time = first.finished_at + SECONDS_PER_MINUTE
        self.assertFalse(backup_is_fresh(first, check_time))

    def test_healthy_backup_passes(self):
        backup = take_backup(DatabaseNode("replica-b", 1000.0), finished_at=1600.0)
        self.assertTrue(backup_is_fresh(backup, now=1000.0 + RPO_SECONDS))

    def test_backup_exactly_at_the_rpo_passes(self):
        backup = take_backup(DatabaseNode("replica-b", 0.0), finished_at=60.0)
        self.assertTrue(backup_is_fresh(backup, now=RPO_SECONDS))
        self.assertFalse(backup_is_fresh(backup, now=RPO_SECONDS + 1))


class FixSourceSelection(unittest.TestCase):
    def test_stalled_replica_is_skipped_for_a_healthy_one(self):
        now = 3 * SECONDS_PER_HOUR
        self.assertEqual(choose_backup_source(cluster_at(now), now).name, "replica-b")

    def test_order_of_replicas_does_not_matter(self):
        now = 3 * SECONDS_PER_HOUR
        nodes = cluster_at(now, stalled_replica_first=False)
        self.assertEqual(choose_backup_source(nodes, now).name, "replica-b")

    def test_falls_back_to_primary_when_every_replica_lags(self):
        now = 3 * SECONDS_PER_HOUR
        nodes = [DatabaseNode("primary", now, is_primary=True), DatabaseNode("replica-a", 0.0)]
        self.assertEqual(choose_backup_source(nodes, now).name, "primary")

    def test_replica_exactly_at_the_lag_limit_is_still_used(self):
        now = 1000.0
        nodes = [DatabaseNode("primary", now, is_primary=True),
                 DatabaseNode("replica-a", now - MAX_SOURCE_LAG_SECONDS)]
        self.assertEqual(choose_backup_source(nodes, now).name, "replica-a")

    def test_no_usable_source_raises(self):
        with self.assertRaises(RuntimeError):
            choose_backup_source([DatabaseNode("replica-a", 0.0)], now=SECONDS_PER_HOUR)

    def test_restore_after_fix_loses_only_time_since_last_backup(self):
        latest = run_hourly_backups(choose_backup_source)[-1]
        self.assertTrue(backup_is_fresh(latest, FAILURE_TIME))
        self.assertEqual(data_lost_on_restore(latest, FAILURE_TIME), 30 * SECONDS_PER_MINUTE + 2)

    def test_lag_is_never_negative_when_replica_clock_is_ahead(self):
        self.assertEqual(replication_lag(DatabaseNode("replica-a", 105.0), now=100.0), 0.0)


if __name__ == "__main__":
    unittest.main()
