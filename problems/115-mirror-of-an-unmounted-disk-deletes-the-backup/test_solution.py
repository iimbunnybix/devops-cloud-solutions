import tempfile
import unittest
from pathlib import Path

from solution import (MARKER_NAME, SourceNotReady, TooManyDeletions, list_files, naive_mirror,
                      safe_mirror)

INVOICE_COUNT = 19
# 19 invoices and the marker file.
FILE_COUNT = INVOICE_COUNT + 1


class MirrorTestCase(unittest.TestCase):
    """Real folders: a mounted data disk and a backup that is up to date."""

    def setUp(self):
        temporary_folder = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_folder.cleanup)
        root = Path(temporary_folder.name)
        self.source = root / "data"
        self.unmounted = root / "data-without-disk"
        self.backup = root / "backup"
        for folder in (self.source, self.unmounted, self.backup):
            folder.mkdir()
        (self.source / MARKER_NAME).write_text("shop data\n")
        (self.source / "invoices").mkdir()
        for number in range(INVOICE_COUNT):
            self.invoice(number).write_text(f"invoice {number}\n")
        safe_mirror(self.source, self.backup)

    def invoice(self, number: int) -> Path:
        return self.source / "invoices" / f"{number:02d}.txt"

    def delete_invoices(self, count: int) -> None:
        for number in range(count):
            self.invoice(number).unlink()


class ReproduceProblem(MirrorTestCase):
    def test_unmounted_disk_empties_the_backup(self):
        self.assertEqual(len(list_files(self.backup)), FILE_COUNT)
        naive_mirror(self.unmounted, self.backup)
        self.assertEqual(list_files(self.backup), set())


class FixMissingDisk(MirrorTestCase):
    def test_unmounted_disk_is_refused_and_the_backup_is_untouched(self):
        with self.assertRaisesRegex(SourceNotReady, "is the disk mounted"):
            safe_mirror(self.unmounted, self.backup)
        self.assertEqual(len(list_files(self.backup)), FILE_COUNT)

    def test_folder_that_does_not_exist_is_refused(self):
        with self.assertRaises(SourceNotReady):
            safe_mirror(self.source / "missing", self.backup)


class FixTooManyDeletions(MirrorTestCase):
    def test_mass_deletion_on_a_mounted_disk_is_refused(self):
        self.delete_invoices(5)
        with self.assertRaisesRegex(TooManyDeletions, "would delete 5 of 20 files"):
            safe_mirror(self.source, self.backup)
        self.assertEqual(len(list_files(self.backup)), FILE_COUNT)

    def test_refused_run_does_not_copy_anything_either(self):
        self.delete_invoices(5)
        self.invoice(10).write_text("changed\n")
        with self.assertRaises(TooManyDeletions):
            safe_mirror(self.source, self.backup)
        self.assertEqual((self.backup / "invoices" / "10.txt").read_text(), "invoice 10\n")

    def test_exactly_the_limit_is_allowed(self):
        self.delete_invoices(4)
        self.assertEqual(len(safe_mirror(self.source, self.backup).to_delete), 4)

    def test_person_can_allow_a_planned_cleanup(self):
        self.delete_invoices(15)
        safe_mirror(self.source, self.backup, max_delete_share=1.0)
        self.assertEqual(len(list_files(self.backup)), FILE_COUNT - 15)


class FixKeepsMirroring(MirrorTestCase):
    def test_new_and_changed_files_are_copied(self):
        self.invoice(0).write_text("corrected\n")
        self.invoice(50).write_text("new\n")
        plan = safe_mirror(self.source, self.backup)
        self.assertEqual(plan.to_copy, [Path("invoices/00.txt"), Path("invoices/50.txt")])
        self.assertEqual((self.backup / "invoices" / "00.txt").read_text(), "corrected\n")

    def test_second_run_has_nothing_to_do(self):
        plan = safe_mirror(self.source, self.backup)
        self.assertEqual((plan.to_copy, plan.to_delete), ([], []))

    def test_first_run_into_an_empty_backup_works(self):
        empty_backup = self.backup / "new-place"
        empty_backup.mkdir()
        self.assertEqual(len(safe_mirror(self.source, empty_backup).to_copy), FILE_COUNT)


if __name__ == "__main__":
    unittest.main()
