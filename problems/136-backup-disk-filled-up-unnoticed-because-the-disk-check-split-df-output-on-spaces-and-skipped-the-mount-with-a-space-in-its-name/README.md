# 136 · Backup disk filled up unnoticed, because the disk check split df output on spaces and skipped the mount with a space in its name

## Problem
A company's backup servers run a disk check every five minutes that alerts at 90% used.
A new 500 GB volume for nightly database dumps was mounted at `/srv/nightly backups`
(the directory name came from a Windows file share it replaced). It filled up over a
weekend, every nightly backup after that failed with "No space left on device", and the
failures were only found a week later when a restore was needed for an unrelated
incident. The disk check had never reported that volume, full or empty.

## Root cause
The check ran `df`, split each line on whitespace, and took the last field as the mount
point and the field before it as `Use%`. `df` prints mount points as they are, spaces
included, so the backup volume's line had one field too many:
`/dev/sdb1 515928320 495291187 4590765 100% /srv/nightly backups`. The "Use%" field came
out as `/srv/nightly`, `int()` failed, and the `except ValueError: continue` that was
written for pseudo filesystems showing `-` silently skipped the line. The real
filesystem at 100% never reached the threshold check. Human-oriented command output has
no reliable field separator; any parser of it breaks on the first unusual name.

## Solution
- **Read the mount table, not df**: `real_mount_points` parses text in `/proc/mounts`
  format. There the kernel escapes space, tab, newline and backslash in paths as octal
  (`\040`, `\011`, `\012`, `\134`), so splitting on spaces is safe, and
  `decode_mount_path` turns `/srv/nightly\040backups` back into the real path.
  Pseudo filesystems are skipped by **type** (`proc`, `tmpfs`, ...), not by "the number
  did not parse".
- **Ask the kernel for numbers**: `os.statvfs` returns block counts directly, and
  `used_percent` computes them like `df` does: used / (used + available to users),
  rounded up. The test data gives the same 43% and 100% that `df` printed.
- **Never skip silently**: a mount whose `statvfs` call fails (a dead NFS server, a
  removed path) is returned in a separate "unmeasured" list so it can alert too.

## Trade-offs
- `/proc/mounts` is Linux-specific; on other systems use `psutil.disk_partitions()` or
  the platform's API. If you must run a command, use the portable format
  (`df -P`, one line per filesystem) and split only the first five fields
  (`line.split(maxsplit=5)`), keeping the rest as the mount point.
- `statvfs` on a hung NFS mount can block for a long time instead of failing. Run the
  check with a timeout per mount, or in a subprocess, so one dead mount does not stop
  the others being checked.
- Node-exporter style agents already expose filesystem metrics per mount; alerting on
  those avoids home-grown parsing altogether. Mount points with spaces still deserve a
  test there, because label handling and dashboards can break on them too.
- Alerting on the absence of data (problem 031) would also have caught this: a mount
  that exists but has no measurement should itself be an alert.

## Run
```bash
python -m unittest -v test_solution.py
```
