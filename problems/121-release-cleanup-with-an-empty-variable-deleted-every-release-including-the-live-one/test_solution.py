import os
import tempfile
import unittest

from solution import (LIVE_LINK_NAME, ROOT_SETTING, RELEASE_SETTING, UnsafeCleanupError,
                      naive_cleanup, plan_cleanup, safe_cleanup)

RELEASES = ["release-20261215-0900", "release-20261216-0900",
            "release-20261217-0900", "release-20261218-0900"]
OLDEST = RELEASES[0]
LIVE = RELEASES[-1]


class ReleaseRootTestCase(unittest.TestCase):
    """Builds a throwaway release root with four releases and a live symlink."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.temp_dir.name)
        for name in RELEASES:
            os.makedirs(os.path.join(self.root, name, "app"))
        os.symlink(os.path.join(self.root, LIVE), os.path.join(self.root, LIVE_LINK_NAME))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def environ(self, release: str | None) -> dict[str, str]:
        env = {ROOT_SETTING: self.root}
        if release is not None:
            env[RELEASE_SETTING] = release
        return env

    def remaining_releases(self) -> list[str]:
        return sorted(name for name in os.listdir(self.root) if name.startswith("release-"))


class ReproduceProblem(ReleaseRootTestCase):
    def test_unset_release_wipes_every_release_and_the_live_link(self):
        removed = naive_cleanup(self.environ(None))
        self.assertEqual(len(removed), 5)
        self.assertEqual(os.listdir(self.root), [])

    def test_empty_release_value_wipes_everything_too(self):
        naive_cleanup(self.environ(""))
        self.assertEqual(self.remaining_releases(), [])

    def test_naive_job_works_when_the_variable_is_set(self):
        naive_cleanup(self.environ(OLDEST))
        # It empties the directory but leaves the shell behind; the real damage
        # only shows up when the variable is missing.
        self.assertEqual(os.listdir(os.path.join(self.root, OLDEST)), [])


class FixRefuseUnsafeTargets(ReleaseRootTestCase):
    def test_unset_release_is_rejected_and_nothing_is_deleted(self):
        with self.assertRaises(UnsafeCleanupError):
            safe_cleanup(self.environ(None), dry_run=False)
        self.assertEqual(self.remaining_releases(), RELEASES)

    def test_blank_release_is_rejected(self):
        with self.assertRaises(UnsafeCleanupError):
            plan_cleanup(self.environ("   "))

    def test_missing_root_is_rejected(self):
        with self.assertRaises(UnsafeCleanupError):
            plan_cleanup({RELEASE_SETTING: OLDEST})

    def test_parent_directory_name_is_rejected(self):
        with self.assertRaises(UnsafeCleanupError):
            plan_cleanup(self.environ(".."))

    def test_wildcard_name_is_rejected(self):
        with self.assertRaises(UnsafeCleanupError):
            plan_cleanup(self.environ("*"))

    def test_live_release_is_refused(self):
        with self.assertRaises(UnsafeCleanupError):
            safe_cleanup(self.environ(LIVE), dry_run=False)
        self.assertIn(LIVE, self.remaining_releases())

    def test_release_entry_symlinked_outside_root_is_refused(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            sneaky = "release-20261201-0000"
            os.symlink(elsewhere, os.path.join(self.root, sneaky))
            with self.assertRaises(UnsafeCleanupError):
                plan_cleanup(self.environ(sneaky))

    def test_release_that_does_not_exist_is_refused(self):
        with self.assertRaises(UnsafeCleanupError):
            plan_cleanup(self.environ("release-20990101-0000"))


class FixDeleteExactlyOneRelease(ReleaseRootTestCase):
    def test_dry_run_reports_the_target_and_deletes_nothing(self):
        planned = safe_cleanup(self.environ(OLDEST))
        self.assertEqual(planned, [os.path.join(self.root, OLDEST)])
        self.assertEqual(self.remaining_releases(), RELEASES)

    def test_real_run_deletes_only_the_old_release(self):
        safe_cleanup(self.environ(OLDEST), dry_run=False)
        self.assertEqual(self.remaining_releases(), RELEASES[1:])
        self.assertTrue(os.path.isdir(os.path.join(self.root, LIVE_LINK_NAME)))


if __name__ == "__main__":
    unittest.main()
