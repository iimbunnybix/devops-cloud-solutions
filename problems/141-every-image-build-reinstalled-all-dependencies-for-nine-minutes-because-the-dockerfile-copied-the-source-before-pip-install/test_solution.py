import unittest

from solution import Step, build, is_ignored, lint_dockerfile

BASE_IMAGE_SECONDS = 20
COPY_SECONDS = 3
INSTALL_SECONDS = 540  # nine minutes: compiled wheels for numpy, grpc, cryptography
COMPILE_SECONDS = 10
COMMITS = 20
COMMITS_CHANGING_REQUIREMENTS = {7, 15}
DOCKERIGNORE = [".git", "__pycache__", "*.pyc", ".env"]

ORIGINAL_DOCKERFILE = [
    Step("FROM", "python:3.12-slim", BASE_IMAGE_SECONDS),
    Step("COPY", ".", COPY_SECONDS),
    Step("RUN", "pip install -r requirements.txt", INSTALL_SECONDS),
    Step("RUN", "python -m compileall app", COMPILE_SECONDS),
]

FIXED_DOCKERFILE = [
    Step("FROM", "python:3.12-slim", BASE_IMAGE_SECONDS),
    Step("COPY", "requirements.txt", 1),
    Step("RUN", "pip install -r requirements.txt", INSTALL_SECONDS),
    Step("COPY", ".", COPY_SECONDS),
    Step("RUN", "python -m compileall app", COMPILE_SECONDS),
]


def context_at(commit: int) -> dict[str, str]:
    """Repository contents at a commit: code changes every time, requirements rarely."""
    requirement_version = sum(1 for changed in COMMITS_CHANGING_REQUIREMENTS if changed <= commit)
    return {
        "requirements.txt": f"flask==3.0.{requirement_version}\nnumpy==2.1.0\n",
        "app/main.py": f"VERSION = {commit}\n",
        ".git/HEAD": f"commit-{commit}\n",
    }


def seconds_for_commits(dockerfile: list[Step], ignore: list[str] | None = None) -> list[float]:
    """Build once to warm the cache, then build every following commit."""
    cache: set[str] = set()
    build(dockerfile, context_at(0), cache, ignore)
    return [build(dockerfile, context_at(commit), cache, ignore).seconds
            for commit in range(1, COMMITS + 1)]


class ReproduceProblem(unittest.TestCase):
    def test_code_only_commit_reinstalls_dependencies(self):
        cache: set[str] = set()
        build(ORIGINAL_DOCKERFILE, context_at(0), cache)
        result = build(ORIGINAL_DOCKERFILE, context_at(1), cache)
        self.assertIn("RUN pip install -r requirements.txt", result.rebuilt)
        self.assertEqual(result.seconds, COPY_SECONDS + INSTALL_SECONDS + COMPILE_SECONDS)

    def test_twenty_commits_spend_over_three_hours_building(self):
        self.assertEqual(sum(seconds_for_commits(ORIGINAL_DOCKERFILE)), 20 * 553)

    def test_linter_flags_the_original_dockerfile(self):
        self.assertEqual(len(lint_dockerfile(ORIGINAL_DOCKERFILE)), 1)


class FixCopyManifestFirst(unittest.TestCase):
    def test_code_only_commit_reuses_the_dependency_layer(self):
        cache: set[str] = set()
        build(FIXED_DOCKERFILE, context_at(0), cache)
        result = build(FIXED_DOCKERFILE, context_at(1), cache)
        self.assertEqual(result.rebuilt, ["COPY .", "RUN python -m compileall app"])
        self.assertEqual(result.seconds, COPY_SECONDS + COMPILE_SECONDS)

    def test_requirements_change_still_reinstalls(self):
        seconds = seconds_for_commits(FIXED_DOCKERFILE)
        self.assertEqual(seconds[6], 1 + INSTALL_SECONDS + COPY_SECONDS + COMPILE_SECONDS)

    def test_twenty_commits_take_about_twenty_two_minutes(self):
        total = sum(seconds_for_commits(FIXED_DOCKERFILE))
        self.assertEqual(total, 18 * 13 + 2 * 554)

    def test_linter_accepts_the_fixed_dockerfile(self):
        self.assertEqual(lint_dockerfile(FIXED_DOCKERFILE), [])

    def test_identical_context_rebuilds_nothing(self):
        cache: set[str] = set()
        build(FIXED_DOCKERFILE, context_at(3), cache)
        self.assertEqual(build(FIXED_DOCKERFILE, context_at(3), cache).rebuilt, [])


class FixDockerignore(unittest.TestCase):
    def test_git_metadata_change_alone_rebuilds_copy_without_dockerignore(self):
        cache: set[str] = set()
        context = context_at(1)
        build(FIXED_DOCKERFILE, context, cache)
        context[".git/HEAD"] = "merge-commit\n"
        self.assertIn("COPY .", build(FIXED_DOCKERFILE, context, cache).rebuilt)

    def test_git_metadata_change_alone_rebuilds_nothing_with_dockerignore(self):
        cache: set[str] = set()
        context = context_at(1)
        build(FIXED_DOCKERFILE, context, cache, DOCKERIGNORE)
        context[".git/HEAD"] = "merge-commit\n"
        self.assertEqual(build(FIXED_DOCKERFILE, context, cache, DOCKERIGNORE).rebuilt, [])

    def test_ignore_patterns_match_folders_and_file_globs(self):
        self.assertTrue(is_ignored(".git/objects/ab/cd", DOCKERIGNORE))
        self.assertTrue(is_ignored("app/__pycache__/main.cpython-312.pyc", DOCKERIGNORE))
        self.assertFalse(is_ignored("app/main.py", DOCKERIGNORE))


class LinterEdgeCases(unittest.TestCase):
    def test_install_before_any_copy_is_not_flagged(self):
        dockerfile = [Step("FROM", "node:22"), Step("RUN", "npm ci"), Step("COPY", ".")]
        self.assertEqual(lint_dockerfile(dockerfile), [])

    def test_npm_install_after_broad_copy_is_flagged(self):
        dockerfile = [Step("FROM", "node:22"), Step("COPY", "src ."), Step("RUN", "npm ci")]
        self.assertEqual(len(lint_dockerfile(dockerfile)), 1)


if __name__ == "__main__":
    unittest.main()
