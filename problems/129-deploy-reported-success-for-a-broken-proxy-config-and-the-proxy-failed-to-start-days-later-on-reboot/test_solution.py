import unittest

from solution import (CONFIG_PATH, ConfigError, DeployFailed, FakeProxy, ServiceFailedToStart,
                      config_hash, naive_deploy, parse_config, safe_deploy)

GOOD_CONFIG = "listen_port = 443\nupstream = app:8080\ntimeout_seconds = 30\n"
NEW_GOOD_CONFIG = "listen_port = 443\nupstream = app-v2:8080\ntimeout_seconds = 30\n"
# The typo from the incident: a missing '=' on the upstream line.
BROKEN_CONFIG = "listen_port = 443\nupstream app-v2:8080\ntimeout_seconds = 30\n"


def running_proxy() -> FakeProxy:
    proxy = FakeProxy({CONFIG_PATH: GOOD_CONFIG})
    proxy.start()
    return proxy


class ReproduceProblem(unittest.TestCase):
    def test_deploy_of_broken_config_reports_success(self):
        proxy = running_proxy()
        self.assertEqual(naive_deploy(proxy, BROKEN_CONFIG), "success")

    def test_proxy_silently_keeps_the_old_config(self):
        proxy = running_proxy()
        naive_deploy(proxy, BROKEN_CONFIG)
        self.assertEqual(proxy.running_hash, config_hash(GOOD_CONFIG))
        self.assertEqual(len(proxy.error_log), 1)

    def test_next_reboot_cannot_start_the_proxy(self):
        proxy = running_proxy()
        naive_deploy(proxy, BROKEN_CONFIG)
        with self.assertRaises(ServiceFailedToStart):
            proxy.start()


class FixValidateBeforeInstalling(unittest.TestCase):
    def test_broken_config_fails_the_deploy(self):
        proxy = running_proxy()
        with self.assertRaises(DeployFailed):
            safe_deploy(proxy, BROKEN_CONFIG)

    def test_broken_config_never_reaches_the_live_file(self):
        proxy = running_proxy()
        with self.assertRaises(DeployFailed):
            safe_deploy(proxy, BROKEN_CONFIG)
        self.assertEqual(proxy.files[CONFIG_PATH], GOOD_CONFIG)

    def test_reboot_after_rejected_deploy_still_starts(self):
        proxy = running_proxy()
        with self.assertRaises(DeployFailed):
            safe_deploy(proxy, BROKEN_CONFIG)
        proxy.start()
        self.assertEqual(proxy.running_hash, config_hash(GOOD_CONFIG))


class FixConfirmTheReload(unittest.TestCase):
    def test_good_config_is_deployed_and_running(self):
        proxy = running_proxy()
        self.assertEqual(safe_deploy(proxy, NEW_GOOD_CONFIG), "success")
        self.assertEqual(proxy.running_hash, config_hash(NEW_GOOD_CONFIG))

    def test_lost_reload_signal_fails_the_deploy_and_restores_old_file(self):
        proxy = running_proxy()
        proxy.reload_signal_works = False
        with self.assertRaises(DeployFailed):
            safe_deploy(proxy, NEW_GOOD_CONFIG)
        self.assertEqual(proxy.files[CONFIG_PATH], GOOD_CONFIG)


class ParserEdgeCases(unittest.TestCase):
    def test_comments_and_blank_lines_are_ignored(self):
        settings = parse_config("# proxy\n\nlisten_port = 80\n")
        self.assertEqual(settings, {"listen_port": "80"})

    def test_unknown_setting_is_rejected(self):
        with self.assertRaises(ConfigError):
            parse_config("listen_port = 80\nupstreams = app:8080\n")

    def test_out_of_range_port_is_rejected(self):
        with self.assertRaises(ConfigError):
            parse_config("listen_port = 70000\n")

    def test_missing_port_is_rejected(self):
        with self.assertRaises(ConfigError):
            parse_config("upstream = app:8080\n")


if __name__ == "__main__":
    unittest.main()
