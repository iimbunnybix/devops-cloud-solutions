import tempfile
import unittest
from pathlib import Path

from solution import (ARTIFACT_NAME, UNPACK_DIR_NAME, ArtifactVerificationError, build_manifest,
                      build_release_tar, naive_install, offset_of_member, verified_install)

SERVER_COUNT = 10
REQUIRED_FILES = ["app.py", "config.toml", "libpricing.so"]


def make_release() -> bytes:
    """A small release whose last member is a library the app needs to start."""
    return build_release_tar({
        "app.py": b"print('pricing api')\n" * 200,
        "config.toml": b"workers = 8\n" * 100,
        "libpricing.so": bytes(range(256)) * 80,
    })


class FlakyMirror:
    """Returns the artifact cut short for the first ``bad_attempts`` downloads."""

    def __init__(self, artifact: bytes, bad_attempts: int, cut_at: int) -> None:
        self.artifact = artifact
        self.bad_attempts = bad_attempts
        self.cut_at = cut_at
        self.downloads = 0

    def __call__(self, attempt: int) -> bytes:
        self.downloads += 1
        if attempt <= self.bad_attempts:
            return self.artifact[:self.cut_at]
        return self.artifact


def service_starts(install_dir: Path) -> bool:
    """The service crashes at start unless every required file was unpacked."""
    for name in REQUIRED_FILES:
        if not (install_dir / UNPACK_DIR_NAME / name).is_file():
            return False
    return True


class ServerDirs(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.artifact = make_release()
        self.manifest = build_manifest("v42", self.artifact)
        # A cut right before the last member's header leaves a valid, shorter tar.
        self.cut_at = offset_of_member(self.artifact, "libpricing.so")

    def tearDown(self):
        self._temp.cleanup()

    def server_dir(self, number: int) -> Path:
        path = self.root / f"server-{number}"
        path.mkdir()
        return path


class ReproduceProblem(ServerDirs):
    def test_truncated_tar_unpacks_without_error_but_misses_files(self):
        install_dir = self.server_dir(0)
        files = naive_install(FlakyMirror(self.artifact, 1, self.cut_at), install_dir)
        self.assertEqual(files, ["app.py", "config.toml"])
        self.assertFalse(service_starts(install_dir))

    def test_half_the_fleet_crashes_when_every_other_download_is_cut(self):
        crashed = 0
        for number in range(SERVER_COUNT):
            bad_attempts = 1 if number % 2 == 0 else 0
            install_dir = self.server_dir(number)
            naive_install(FlakyMirror(self.artifact, bad_attempts, self.cut_at), install_dir)
            if not service_starts(install_dir):
                crashed += 1
        self.assertEqual(crashed, 5)


class FixVerifyBeforeInstall(ServerDirs):
    def test_whole_fleet_starts_when_retries_get_a_good_copy(self):
        for number in range(SERVER_COUNT):
            bad_attempts = 1 if number % 2 == 0 else 0
            install_dir = self.server_dir(number)
            verified_install(FlakyMirror(self.artifact, bad_attempts, self.cut_at),
                             self.manifest, install_dir)
            self.assertTrue(service_starts(install_dir))

    def test_bad_download_is_retried_until_it_verifies(self):
        mirror = FlakyMirror(self.artifact, 2, self.cut_at)
        verified_install(mirror, self.manifest, self.server_dir(0))
        self.assertEqual(mirror.downloads, 3)

    def test_artifact_that_never_verifies_is_refused(self):
        with self.assertRaises(ArtifactVerificationError):
            verified_install(FlakyMirror(self.artifact, 99, self.cut_at), self.manifest, self.server_dir(0))

    def test_refused_install_keeps_the_running_release(self):
        install_dir = self.server_dir(0)
        verified_install(FlakyMirror(self.artifact, 0, self.cut_at), self.manifest, install_dir)
        live_before = (install_dir / ARTIFACT_NAME).read_bytes()
        newer = build_release_tar({"app.py": b"v43"})
        newer_manifest = build_manifest("v43", newer)
        with self.assertRaises(ArtifactVerificationError):
            verified_install(FlakyMirror(newer, 99, 100), newer_manifest, install_dir)
        self.assertEqual((install_dir / ARTIFACT_NAME).read_bytes(), live_before)
        self.assertTrue(service_starts(install_dir))

    def test_no_partial_temp_file_is_left_behind_after_refusal(self):
        install_dir = self.server_dir(0)
        with self.assertRaises(ArtifactVerificationError):
            verified_install(FlakyMirror(self.artifact, 99, self.cut_at), self.manifest, install_dir)
        self.assertEqual(list(install_dir.iterdir()), [])

    def test_same_size_but_corrupted_artifact_is_refused(self):
        corrupted = bytearray(self.artifact)
        corrupted[-5000] ^= 0xFF
        def corrupted_mirror(attempt: int) -> bytes:
            return bytes(corrupted)

        with self.assertRaises(ArtifactVerificationError):
            verified_install(corrupted_mirror, self.manifest, self.server_dir(0))


if __name__ == "__main__":
    unittest.main()
