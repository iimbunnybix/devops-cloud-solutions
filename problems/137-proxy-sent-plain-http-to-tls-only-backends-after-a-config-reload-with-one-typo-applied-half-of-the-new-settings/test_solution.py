import unittest

from solution import ConfigError, NaiveProxy, ProxyConfig, SafeProxy

OLD_CONFIG = ProxyConfig(upstream_hosts=("old-1", "old-2"), upstream_tls=False, timeout_seconds=5.0)

MIGRATION_WITH_TYPO = """
# move to the new TLS-only cluster
upstream_hosts = new-1, new-2
timeout_seconds = 5s
upstream_tls = true
"""

MIGRATION_FIXED = MIGRATION_WITH_TYPO.replace("5s", "5")


class ReproduceProblem(unittest.TestCase):
    def test_failed_reload_leaves_new_hosts_with_old_tls_setting(self):
        proxy = NaiveProxy(OLD_CONFIG)
        with self.assertRaises(ConfigError):
            proxy.reload(MIGRATION_WITH_TYPO)
        self.assertEqual(proxy.config.upstream_hosts, ("new-1", "new-2"))
        self.assertFalse(proxy.config.upstream_tls)


class FixAllOrNothing(unittest.TestCase):
    def test_failed_reload_keeps_the_old_config_entirely(self):
        proxy = SafeProxy(OLD_CONFIG)
        self.assertFalse(proxy.reload(MIGRATION_WITH_TYPO))
        self.assertEqual(proxy.config, OLD_CONFIG)

    def test_failed_reload_is_recorded_with_the_line_number(self):
        proxy = SafeProxy(OLD_CONFIG)
        proxy.reload(MIGRATION_WITH_TYPO)
        self.assertFalse(proxy.last_reload_ok)
        self.assertIn("line 4", proxy.last_reload_error)

    def test_valid_reload_applies_every_setting_together(self):
        proxy = SafeProxy(OLD_CONFIG)
        self.assertTrue(proxy.reload(MIGRATION_FIXED))
        self.assertEqual(proxy.config, ProxyConfig(("new-1", "new-2"), True, 5.0))
        self.assertTrue(proxy.last_reload_ok)

    def test_successful_reload_clears_the_previous_error(self):
        proxy = SafeProxy(OLD_CONFIG)
        proxy.reload(MIGRATION_WITH_TYPO)
        proxy.reload(MIGRATION_FIXED)
        self.assertEqual(proxy.last_reload_error, "")


class FixValidation(unittest.TestCase):
    def assert_rejected(self, text: str) -> None:
        proxy = SafeProxy(OLD_CONFIG)
        self.assertFalse(proxy.reload(text))
        self.assertEqual(proxy.config, OLD_CONFIG)

    def test_misspelled_boolean_is_rejected_not_read_as_false(self):
        self.assert_rejected("upstream_tls = ture")

    def test_unknown_setting_is_rejected(self):
        self.assert_rejected("upstream_tsl = true")

    def test_empty_host_list_is_rejected(self):
        self.assert_rejected("upstream_hosts = ,")

    def test_zero_timeout_is_rejected(self):
        self.assert_rejected("timeout_seconds = 0")

    def test_line_without_equals_sign_is_rejected(self):
        self.assert_rejected("upstream_tls true")


if __name__ == "__main__":
    unittest.main()
