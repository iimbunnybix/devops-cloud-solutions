import unittest

from solution import (
    BOOL,
    INT,
    STRING,
    ConfigError,
    find_type_guessing_changes,
    load_with_schema,
    naive_load,
)

DEPLOY_FILE = """\
# checkout service, Nordic rollout
service: checkout
release: 1.10
country: NO
billing_account: 012345
replicas: 12
canary: off
"""

DEPLOY_SCHEMA = {
    "service": STRING,
    "release": STRING,
    "country": STRING,
    "billing_account": STRING,
    "replicas": INT,
    "canary": BOOL,
}


class ReproduceProblem(unittest.TestCase):
    def setUp(self) -> None:
        self.config = naive_load(DEPLOY_FILE)

    def test_release_1_10_is_read_as_float_1_1(self) -> None:
        self.assertEqual(self.config["release"], 1.1)
        self.assertEqual(str(self.config["release"]), "1.1")

    def test_country_code_no_is_read_as_false(self) -> None:
        self.assertIs(self.config["country"], False)

    def test_account_number_with_leading_zero_is_read_as_octal(self) -> None:
        self.assertEqual(self.config["billing_account"], 5349)

    def test_quoting_the_value_avoids_the_guess(self) -> None:
        self.assertEqual(naive_load('release: "1.10"')["release"], "1.10")


class FixSchemaLoader(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_with_schema(DEPLOY_FILE, DEPLOY_SCHEMA)

    def test_release_keeps_the_exact_text(self) -> None:
        self.assertEqual(self.config["release"], "1.10")

    def test_country_code_stays_a_string(self) -> None:
        self.assertEqual(self.config["country"], "NO")

    def test_account_number_keeps_its_leading_zero(self) -> None:
        self.assertEqual(self.config["billing_account"], "012345")

    def test_int_and_bool_keys_are_converted(self) -> None:
        self.assertEqual(self.config["replicas"], 12)
        self.assertIs(self.config["canary"], False)

    def test_quoted_values_are_unquoted(self) -> None:
        text = DEPLOY_FILE.replace("release: 1.10", "release: '1.10'")
        self.assertEqual(load_with_schema(text, DEPLOY_SCHEMA)["release"], "1.10")


class FixRejectsAmbiguousValues(unittest.TestCase):
    def load_replacing(self, old: str, new: str) -> dict[str, object]:
        return load_with_schema(DEPLOY_FILE.replace(old, new), DEPLOY_SCHEMA)

    def test_int_with_leading_zero_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("replicas: 12", "replicas: 012")

    def test_int_written_as_decimal_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("replicas: 12", "replicas: 12.0")

    def test_bool_key_with_non_bool_word_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("canary: off", "canary: maybe")

    def test_missing_key_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("replicas: 12\n", "")

    def test_unknown_key_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("replicas: 12", "replicas: 12\nreplica: 3")

    def test_duplicate_key_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("replicas: 12", "replicas: 12\nreplicas: 3")

    def test_line_without_colon_is_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self.load_replacing("replicas: 12", "replicas 12")


class FixLintExistingFiles(unittest.TestCase):
    def test_lint_lists_every_value_the_naive_loader_changes(self) -> None:
        changes = find_type_guessing_changes(DEPLOY_FILE)
        self.assertEqual(changes["release"], ("1.10", "1.1"))
        self.assertEqual(changes["country"], ("NO", "false"))
        self.assertEqual(changes["billing_account"], ("012345", "5349"))

    def test_lint_ignores_values_that_survive_unchanged(self) -> None:
        changes = find_type_guessing_changes(DEPLOY_FILE)
        self.assertNotIn("service", changes)
        self.assertNotIn("replicas", changes)

    def test_lint_ignores_quoted_values(self) -> None:
        self.assertEqual(find_type_guessing_changes('country: "NO"'), {})


if __name__ == "__main__":
    unittest.main()
