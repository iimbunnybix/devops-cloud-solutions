import unittest

from solution import (
    FakeFileTable,
    MalformedUpload,
    TooManyOpenFiles,
    fd_usage_alert,
    naive_import,
    safe_import,
)

GOOD = "sku,qty\nTEA,2\nKETTLE,1\n"
BAD = "sku,qty\nTEA,2,extra\n"
MALFORMED_EVERY = 50     # 2% of uploads are malformed


def upload_name(number: int) -> str:
    return "bad.csv" if number % MALFORMED_EVERY == 0 else "good.csv"


def run_uploads(import_function, table: FakeFileTable, count: int) -> int | None:
    """Import ``count`` uploads; return the upload number that hit EMFILE, or None."""
    for number in range(1, count + 1):
        try:
            import_function(table, upload_name(number))
        except MalformedUpload:
            pass
        except TooManyOpenFiles:
            return number
    return None


def new_table(limit: int = 1024) -> FakeFileTable:
    return FakeFileTable({"good.csv": GOOD, "bad.csv": BAD}, limit=limit)


class ReproduceProblem(unittest.TestCase):
    def test_every_malformed_upload_leaks_one_descriptor(self):
        table = new_table()
        run_uploads(naive_import, table, 1000)
        self.assertEqual(table.open_count, 20)

    def test_worker_runs_out_of_descriptors_after_about_fifty_thousand_uploads(self):
        failed_at = run_uploads(naive_import, new_table(), 60_000)
        self.assertEqual(failed_at, 51_201)


class FixCloseOnErrorPath(unittest.TestCase):
    def test_malformed_upload_does_not_leak(self):
        table = new_table()
        with self.assertRaises(MalformedUpload):
            safe_import(table, "bad.csv")
        self.assertEqual(table.open_count, 0)

    def test_unexpected_parser_crash_does_not_leak(self):
        def crashing_parser(text):
            raise RuntimeError("bug in parser")

        table = new_table()
        with self.assertRaises(RuntimeError):
            safe_import(table, "good.csv", crashing_parser)
        self.assertEqual(table.open_count, 0)

    def test_worker_survives_sixty_thousand_uploads(self):
        table = new_table()
        self.assertIsNone(run_uploads(safe_import, table, 60_000))
        self.assertEqual(table.open_count, 0)

    def test_good_upload_returns_row_count(self):
        self.assertEqual(safe_import(new_table(), "good.csv"), 3)


class FixUsageAlert(unittest.TestCase):
    def test_no_alert_below_the_threshold(self):
        self.assertIsNone(fd_usage_alert(800, 1024))

    def test_alert_at_eighty_percent_of_the_limit(self):
        self.assertEqual(fd_usage_alert(820, 1024), "open files at 80% of limit (820/1024)")

    def test_leaking_worker_alerts_long_before_it_fails(self):
        table = new_table()
        run_uploads(naive_import, table, 41_000)
        self.assertIsNotNone(fd_usage_alert(table.open_count, table.limit))

    def test_zero_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            fd_usage_alert(1, 0)


if __name__ == "__main__":
    unittest.main()
