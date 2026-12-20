# 121 · Release cleanup with an empty variable deleted every release, including the live one

## Problem
A web team deploys each build into its own directory under `/srv/releases/`
(`release-20261218-0900`, ...) and switches traffic by pointing the `current`
symlink at the newest one. A nightly job frees disk space by removing the oldest
release, whose name the pipeline passes in `OLD_RELEASE`.

A new staging-like environment was cloned for a customer pilot, and its pipeline
never set `OLD_RELEASE`. The first night, the job ran `rm -rf "$RELEASES_ROOT/$OLD_RELEASE"/*`,
which became `rm -rf /srv/releases/*`. Every release directory and the `current`
symlink were gone; the web server returned 404s until someone redeployed by hand.
In the tests the release root holds four releases plus `current`, and the
original job removes all **5** entries.

## Root cause
The delete target was built by string concatenation from configuration that was
assumed to be present. An unset or empty variable is not an error in a shell
(or in `environ.get(name, "")`): the join simply drops a path segment, so the
target widens from "one release" to "the parent of every release". Nothing
checked that the final path was a single old release, or that it was not the
release currently serving traffic.

## Solution
`safe_cleanup` treats deletion as something that must be proven safe first:
- `require_setting` fails fast when `RELEASES_ROOT` or `OLD_RELEASE` is missing
  or blank, instead of letting the path collapse.
- `validate_release_name` accepts only names the deploy tool produces
  (`release-YYYYMMDD-HHMM`), which also rules out `..`, `/` and `*`.
- `resolve_release_path` resolves symlinks with `realpath` and requires the
  result to be a direct child of the resolved root and an existing directory,
  so a release entry that links elsewhere is refused.
- The release that `current` points at is never deleted.
- The default is a dry run that only returns the path it would remove, so the
  job log shows the target before anyone flips it to a real run.

## Trade-offs
- A strict name pattern means renaming the release scheme needs a code change;
  that friction is intended for a job that deletes data.
- `realpath` checks and the deletion are not atomic: someone could swap a
  directory for a symlink in between. On a host only the deploy user can write
  to, this is acceptable; otherwise open the directory with `os.open` and use
  the `dir_fd` variants of `rmtree`.
- In shell scripts the equivalents are `set -u` and `${OLD_RELEASE:?}`, which
  abort on an unset or empty variable. They stop this incident but not a wrong
  value, so the inside-the-root and live-release checks are still worth having.
- Keeping the last N releases by listing the directory (instead of passing a
  name in) removes the dependency on pipeline config entirely, but needs the
  same live-release guard.

## Run
```bash
python -m unittest -v test_solution.py
```
