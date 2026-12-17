# 115 · The nightly backup job deleted the whole backup on the same night the data disk failed to mount

## Problem
A small company mirrored its file server to a second machine every night. The job made the
backup an exact copy: new files were copied, and files that no longer existed in the source
were deleted.

After a reboot the data disk was not mounted. The folder `/data` still existed, but it was
**empty**. The job ran at 02:00, saw a source without files and did what it was told: it
deleted everything in the backup. It finished quickly and reported success.

The disk turned out to be broken the next day, and the only other copy was gone. The test
shows the same with 20 files: after one run with an unmounted source, 0 are left.

## Root cause
The job treated "the file is not in the source" as "somebody deleted the file". An unmounted
disk gives the same picture. On Linux the folder where a disk is mounted exists without the
disk too, so the job does not even get an error.

The second cause: nothing checked whether the planned changes were plausible. Deleting
100% of a backup in one night is never normal, but no rule said so.

## Solution
`safe_mirror` runs all checks before it changes anything:

1. **Marker file.** A small file, `.this-is-the-data-disk`, is stored on the data disk itself.
   If it is missing, the disk is not mounted and the job stops.
2. **Deletion limit.** The job first makes a plan. If the plan would delete more than 20% of
   the files in the backup, it stops. This also catches a mass deletion by a script or an
   employee while the disk is mounted.
3. **Copy first, delete last.** A crash in the middle leaves extra files, never missing ones.

A planned cleanup is still possible: a person runs the job once with a higher limit.

## Trade-offs
- A stopped job means no new backup that night. It must raise an alert, or the backup slowly
  gets old without anyone noticing.
- The limit counts files. One deleted 50 GB database file among thousands of photos stays
  below it, so add a limit for bytes if your files differ a lot in size.
- **A mirror is not a complete backup.** A file that is damaged or deleted by mistake is gone
  from the mirror after the next run. Keep older versions too, for example with snapshots.
- With `rsync --delete` you can get similar protection: check the marker file in the script
  before the call and add `--max-delete=NUM`.
- This example reads whole files to compare them. For large data compare size and
  modification time, as rsync does by default.

## Run
```bash
python -m unittest -v test_solution.py
```
