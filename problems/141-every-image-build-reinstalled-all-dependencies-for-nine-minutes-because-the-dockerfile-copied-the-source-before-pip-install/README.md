# 141 · Every image build reinstalled all dependencies for nine minutes, even for a one-line fix, because the Dockerfile copied the source before pip install

## Problem
A Python API's CI pipeline builds a container image on every commit. The
image installs heavy dependencies (numpy, grpc, cryptography), which takes
about nine minutes. The cache was set up and the base image was always
reused, yet every build, including one-line hotfixes, spent those nine
minutes in `pip install`. A production hotfix during an incident waited
for the full install like everything else, and CI runners were saturated
most of the day.

The tests model 20 commits after a warm build, two of which change
`requirements.txt`. With the original Dockerfile every commit takes 553
seconds: **11,060 seconds (just over 3 hours)** of building. With the fix
they take **1,342 seconds (about 22 minutes)**: 13 seconds for each
code-only commit and 554 seconds for the two that change dependencies.

## Root cause
```dockerfile
FROM python:3.12-slim
COPY . /app
RUN pip install -r requirements.txt
```
A build layer is reused only when its instruction **and every layer before
it** are unchanged. For a `COPY`, "unchanged" means the copied files have
the same contents. `COPY .` copies the whole repository, so any change to
any file (and here, even the `.git` directory) makes it a new layer, and
every layer after it, including the dependency install, must run again.
The install only depends on `requirements.txt`, but the Dockerfile made it
depend on everything.

## Solution
- **Copy the dependency manifest first.** The fixed Dockerfile copies only
  `requirements.txt`, installs, then copies the rest of the source. A
  code-only commit now reuses the install layer and rebuilds only the last
  `COPY .` and `compileall` steps; a commit that changes requirements still
  reinstalls, as it must.
- **`.dockerignore`.** `.git`, `__pycache__`, `*.pyc` and `.env` are
  excluded, so a commit that changes only Git metadata (a merge commit, a
  re-run) rebuilds nothing, and secrets in `.env` never enter the image.
- **A lint check** (`lint_dockerfile`) fails a Dockerfile where `pip
  install`, `npm ci` and similar commands run after a `COPY .`, so the slow
  order does not come back.
- `solution.py` models the cache: a layer's key is a hash of the parent
  key, the instruction, and for `COPY` a hash of the copied files' paths
  and contents.

## Trade-offs
- CI runners are often fresh machines with no local cache. The ordering
  only helps if the cache is shared: a registry cache (`--cache-from` /
  BuildKit `--cache-to type=registry`) or a persistent builder.
- Splitting manifests only works if they pin versions. An unpinned
  `requirements.txt` reuses the cached layer and silently keeps old
  versions until something else invalidates it; use a lock file with
  hashes.
- BuildKit cache mounts (`RUN --mount=type=cache,target=/root/.cache/pip`)
  make even a reinstall faster by keeping downloaded wheels, and
  multi-stage builds keep build tools out of the final image; both combine
  with this fix.
- The model treats file content as the only input; real Docker also hashes
  file metadata such as permissions, so a `chmod` alone can invalidate a
  layer.

## Run
```bash
python -m unittest -v test_solution.py
```
