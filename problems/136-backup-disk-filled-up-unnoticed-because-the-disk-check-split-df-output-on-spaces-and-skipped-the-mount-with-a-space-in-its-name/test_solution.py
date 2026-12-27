import os
import unittest

from solution import check_disks, decode_mount_path, disks_to_alert, naive_parse_df

BACKUP_MOUNT = "/srv/nightly backups"

DF_OUTPUT = """Filesystem     1K-blocks      Used Available Use% Mounted on
/dev/nvme0n1p1  51475068  20590027  28248657  43% /
tmpfs            8126244         0   8126244   0% /dev/shm
/dev/sdb1      515928320 495291187   4590765  100% /srv/nightly backups
"""

PROC_MOUNTS = """/dev/nvme0n1p1 / ext4 rw,relatime 0 0
proc /proc proc rw,nosuid 0 0
tmpfs /dev/shm tmpfs rw,nosuid 0 0
/dev/sdb1 /srv/nightly\\040backups ext4 rw,relatime 0 0
"""


def statvfs_result(total: int, free: int, available: int) -> os.statvfs_result:
    """Build the tuple os.statvfs returns (only the block fields matter here)."""
    block_size = 4096
    return os.statvfs_result((block_size, block_size, total, free, available,
                              0, 0, 0, 0, 255))


class FakeKernel:
    """Answers statvfs for known paths and fails like a dead mount for others."""

    def __init__(self, filesystems: dict) -> None:
        self.filesystems = filesystems

    def __call__(self, path: str) -> os.statvfs_result:
        if path not in self.filesystems:
            raise OSError(5, "Input/output error", path)
        return self.filesystems[path]


KERNEL = FakeKernel({
    "/": statvfs_result(total=12_868_767, free=7_721_100, available=7_062_164),
    BACKUP_MOUNT: statvfs_result(total=128_982_080, free=5_160_000, available=1_147_691),
})


class ReproduceProblem(unittest.TestCase):
    def test_mount_with_a_space_is_silently_skipped(self):
        mount_points = [usage.mount_point for usage in naive_parse_df(DF_OUTPUT)]
        self.assertEqual(mount_points, ["/", "/dev/shm"])

    def test_full_backup_disk_raises_no_alert(self):
        self.assertEqual(disks_to_alert(naive_parse_df(DF_OUTPUT)), [])


class FixMountTableAndStatvfs(unittest.TestCase):
    def test_full_backup_disk_alerts(self):
        usages, unmeasured = check_disks(PROC_MOUNTS, KERNEL)
        self.assertEqual(disks_to_alert(usages), [BACKUP_MOUNT])
        self.assertEqual(unmeasured, [])

    def test_used_percent_matches_df(self):
        usages, _ = check_disks(PROC_MOUNTS, KERNEL)
        self.assertEqual({usage.mount_point: usage.used_percent for usage in usages},
                         {"/": 43, BACKUP_MOUNT: 100})

    def test_pseudo_filesystems_are_ignored(self):
        usages, _ = check_disks(PROC_MOUNTS, KERNEL)
        self.assertNotIn("/dev/shm", [usage.mount_point for usage in usages])

    def test_octal_escapes_are_decoded(self):
        self.assertEqual(decode_mount_path(r"/mnt/a\040b\011c\134d"), "/mnt/a b\tc\\d")

    def test_unreadable_mount_is_reported_not_skipped(self):
        mounts = "nas:/exports /mnt/nas nfs4 rw 0 0\n"
        usages, unmeasured = check_disks(mounts, KERNEL)
        self.assertEqual((usages, unmeasured), ([], ["/mnt/nas"]))

    def test_empty_filesystem_reports_zero_percent(self):
        kernel = FakeKernel({"/empty": statvfs_result(total=0, free=0, available=0)})
        usages, _ = check_disks("/dev/x /empty ext4 rw 0 0\n", kernel)
        self.assertEqual(usages[0].used_percent, 0)

    def test_real_root_filesystem_can_be_measured(self):
        usages, unmeasured = check_disks("/dev/root / ext4 rw 0 0\n")
        self.assertEqual(unmeasured, [])
        self.assertTrue(0 <= usages[0].used_percent <= 100)


if __name__ == "__main__":
    unittest.main()
