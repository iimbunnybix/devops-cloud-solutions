import unittest

from solution import (BACKUP_RETENTION_DAYS, BackupSystem, cleanup_keys, run_days,
                      unrestorable_backups)

SIX_MONTHS = 180
ONE_YEAR = 365


def system_with_old_backup() -> BackupSystem:
    """One backup on day 0 with key-0, then key-1 becomes current on day 30."""
    system = BackupSystem()
    system.rotate_key(0)
    system.take_backup(0)
    system.rotate_key(30)
    return system


class ReproduceProblem(unittest.TestCase):
    def test_a_third_of_retained_backups_cannot_be_decrypted(self):
        system = run_days(SIX_MONTHS, use_fix=False)
        self.assertEqual(len(system.backups), BACKUP_RETENTION_DAYS)
        self.assertEqual(len(unrestorable_backups(system)), 30)

    def test_the_lost_backups_are_the_oldest_ones(self):
        lost = unrestorable_backups(run_days(SIX_MONTHS, use_fix=False))
        self.assertEqual((lost[0].day, lost[-1].day), (90, 119))

    def test_nothing_looks_wrong_until_someone_restores(self):
        # Backups are still listed as retained; only their key is gone.
        system = run_days(SIX_MONTHS, use_fix=False)
        self.assertEqual(system.backups[0].day, 90)
        self.assertNotIn(system.backups[0].key_id, system.keys)


class FixKeysFollowBackups(unittest.TestCase):
    def test_every_retained_backup_is_restorable(self):
        for days in (SIX_MONTHS, ONE_YEAR):
            with self.subTest(days=days):
                self.assertEqual(unrestorable_backups(run_days(days, use_fix=True)), [])

    def test_key_used_by_a_retained_backup_is_kept_past_the_grace_period(self):
        system = system_with_old_backup()
        cleanup_keys(system, today=80)
        self.assertIn("key-0", system.keys)

    def test_key_is_deleted_once_its_last_backup_expires(self):
        system = system_with_old_backup()
        system.expire_backups(today=BACKUP_RETENTION_DAYS)
        cleanup_keys(system, today=BACKUP_RETENTION_DAYS)
        self.assertNotIn("key-0", system.keys)

    def test_current_key_is_never_deleted(self):
        system = BackupSystem()
        system.rotate_key(0)
        cleanup_keys(system, today=1000)
        self.assertIn("key-0", system.keys)

    def test_old_keys_do_not_pile_up(self):
        system = run_days(ONE_YEAR, use_fix=True)
        self.assertLessEqual(len(system.keys), 4)

    def test_key_ids_are_never_reused_after_deletions(self):
        system = run_days(ONE_YEAR, use_fix=True)
        self.assertEqual(system.current_key_id, "key-12")


if __name__ == "__main__":
    unittest.main()
