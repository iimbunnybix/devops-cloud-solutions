"""Stop a one-line code change from reinstalling every dependency in the image build.

The Dockerfile ran ``COPY . /app`` and then ``RUN pip install -r
requirements.txt``. A build layer is reused only if its instruction and
everything before it are unchanged, and a COPY layer changes whenever any
copied file changes. So every commit invalidated the COPY layer and the
nine-minute dependency install after it, even when requirements.txt was
untouched.

This module models the layer cache (key = parent key + instruction + digest
of copied files), shows the slow and the reordered Dockerfile, applies
.dockerignore patterns, and lints for a broad COPY placed before a
dependency install.
"""
from __future__ import annotations

import fnmatch
import hashlib
from dataclasses import dataclass, field

INSTALL_MARKERS = ("pip install", "npm ci", "npm install", "poetry install", "bundle install")
BROAD_COPY_SOURCE = "."


@dataclass(frozen=True)
class Step:
    """One Dockerfile instruction and how long it takes when not cached."""
    kind: str                      # FROM, COPY or RUN
    argument: str                  # image, shell command, or space-separated COPY sources
    seconds: float = 0.0

    @property
    def copy_sources(self) -> list[str]:
        return self.argument.split() if self.kind == "COPY" else []


@dataclass
class BuildResult:
    seconds: float = 0.0
    rebuilt: list[str] = field(default_factory=list)  # steps that missed the cache


def is_ignored(path: str, ignore_patterns: list[str]) -> bool:
    """True if .dockerignore excludes the path or any folder it is in."""
    parts = path.split("/")
    for depth in range(1, len(parts) + 1):
        prefix = "/".join(parts[:depth])
        for pattern in ignore_patterns:
            if fnmatch.fnmatch(prefix, pattern) or fnmatch.fnmatch(parts[depth - 1], pattern):
                return True
    return False


def source_matches(path: str, source: str) -> bool:
    """Does a COPY source ("." , a file, or a folder) include this path?"""
    if source == BROAD_COPY_SOURCE:
        return True
    return path == source or path.startswith(source.rstrip("/") + "/")


def copy_digest(step: Step, context: dict[str, str], ignore_patterns: list[str]) -> str:
    """Hash of every file the COPY would send, so changed files change the key."""
    digest = hashlib.sha256()
    for path in sorted(context):
        if is_ignored(path, ignore_patterns):
            continue
        if any(source_matches(path, source) for source in step.copy_sources):
            digest.update(path.encode() + b"\0" + context[path].encode() + b"\0")
    return digest.hexdigest()


def layer_key(parent_key: str, step: Step, context: dict[str, str], ignore_patterns: list[str]) -> str:
    """A layer is reusable only if its parent, instruction and inputs all match."""
    inputs = copy_digest(step, context, ignore_patterns) if step.kind == "COPY" else ""
    text = f"{parent_key}\n{step.kind} {step.argument}\n{inputs}"
    return hashlib.sha256(text.encode()).hexdigest()


def build(dockerfile: list[Step], context: dict[str, str], cache: set[str],
          ignore_patterns: list[str] | None = None) -> BuildResult:
    """Build the image, reusing cached layers; returns time spent and rebuilt steps."""
    ignore_patterns = ignore_patterns or []
    result = BuildResult()
    parent_key = ""
    for step in dockerfile:
        key = layer_key(parent_key, step, context, ignore_patterns)
        if key not in cache:
            # A miss here also changes the key of every later layer.
            result.seconds += step.seconds
            result.rebuilt.append(f"{step.kind} {step.argument}")
            cache.add(key)
        parent_key = key
    return result


def installs_dependencies(step: Step) -> bool:
    return step.kind == "RUN" and any(marker in step.argument for marker in INSTALL_MARKERS)


def lint_dockerfile(dockerfile: list[Step]) -> list[str]:
    """Flag dependency installs that come after a COPY of the whole context."""
    findings = []
    broad_copy_seen = False
    for step in dockerfile:
        if step.kind == "COPY" and BROAD_COPY_SOURCE in step.copy_sources:
            broad_copy_seen = True
        elif installs_dependencies(step) and broad_copy_seen:
            findings.append(f"'{step.argument}' runs after 'COPY .': any file change reinstalls "
                            "dependencies; copy only the dependency manifests before it")
    return findings
