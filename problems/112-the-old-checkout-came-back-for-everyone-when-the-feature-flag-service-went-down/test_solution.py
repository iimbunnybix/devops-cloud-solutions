import tempfile
import unittest
from pathlib import Path

from solution import (STALE_AFTER_SECONDS, FlagClient, FlagFile, FlagServiceDown, naive_is_enabled)

NEW_CHECKOUT = "new_checkout"
BETA_SEARCH = "beta_search"
DEFAULTS = {NEW_CHECKOUT: True, BETA_SEARCH: False}


class FakeFlagService:
    """Returns its flags, or fails while `down` is True."""

    def __init__(self) -> None:
        self.flags = {NEW_CHECKOUT: True, BETA_SEARCH: True}
        self.down = False

    def fetch_all(self) -> dict[str, bool]:
        if self.down:
            raise FlagServiceDown()
        return dict(self.flags)


class FakeClock:
    def __init__(self) -> None:
        self.current = 1_000.0

    def now(self) -> float:
        return self.current


class FlagClientTestCase(unittest.TestCase):
    """Gives every test a working flag service and an empty directory."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file_path = Path(directory.name) / "flags.json"
        self.service = FakeFlagService()
        self.clock = FakeClock()

    def start_process(self) -> FlagClient:
        """A new application process: empty memory, same disk."""
        client = FlagClient(self.service, FlagFile(self.file_path), self.clock, DEFAULTS)
        client.refresh()
        return client


class ReproduceProblem(FlagClientTestCase):
    def test_outage_turns_a_fully_rolled_out_feature_off(self):
        self.assertTrue(naive_is_enabled(self.service, NEW_CHECKOUT))
        self.service.down = True
        self.assertFalse(naive_is_enabled(self.service, NEW_CHECKOUT))


class FixLastKnownValues(FlagClientTestCase):
    def test_running_process_keeps_its_flags_during_an_outage(self):
        client = self.start_process()
        self.service.down = True
        self.assertFalse(client.refresh())
        self.assertTrue(client.is_enabled(NEW_CHECKOUT))

    def test_process_restarted_during_an_outage_reads_flags_from_disk(self):
        self.start_process()
        self.service.down = True
        restarted = self.start_process()
        # The default for this flag is off, so "on" can only come from the file.
        self.assertTrue(restarted.is_enabled(BETA_SEARCH))

    def test_changed_flag_is_used_after_the_outage(self):
        client = self.start_process()
        self.service.down = True
        client.refresh()
        self.service.down = False
        self.service.flags[NEW_CHECKOUT] = False
        self.assertTrue(client.refresh())
        self.assertFalse(client.is_enabled(NEW_CHECKOUT))


class FixDefaults(FlagClientTestCase):
    def test_new_server_started_during_an_outage_uses_each_flags_default(self):
        self.service.down = True
        client = self.start_process()
        self.assertTrue(client.is_enabled(NEW_CHECKOUT))
        self.assertFalse(client.is_enabled(BETA_SEARCH))

    def test_damaged_file_is_ignored(self):
        self.service.down = True
        for content in (b"", b"{half", b"[]", b'{"new_checkout": "false"}', b"\xff\xfe"):
            with self.subTest(content=content):
                self.file_path.write_bytes(content)
                self.assertTrue(self.start_process().is_enabled(NEW_CHECKOUT))

    def test_misspelled_flag_raises_instead_of_being_silently_off(self):
        with self.assertRaises(KeyError):
            self.start_process().is_enabled("new_chekout")

    def test_flags_still_update_when_the_file_cannot_be_written(self):
        missing_directory = self.file_path.parent / "missing" / "flags.json"
        client = FlagClient(self.service, FlagFile(missing_directory), self.clock, DEFAULTS)
        self.assertTrue(client.refresh())
        self.assertTrue(client.is_enabled(BETA_SEARCH))


class FixStaleAlert(FlagClientTestCase):
    def test_values_are_stale_only_after_the_limit(self):
        client = self.start_process()
        self.clock.current += STALE_AFTER_SECONDS
        self.assertFalse(client.is_stale())
        self.clock.current += 1
        self.assertTrue(client.is_stale())

    def test_process_that_never_reached_the_service_is_stale(self):
        self.service.down = True
        self.assertTrue(self.start_process().is_stale())


if __name__ == "__main__":
    unittest.main()
