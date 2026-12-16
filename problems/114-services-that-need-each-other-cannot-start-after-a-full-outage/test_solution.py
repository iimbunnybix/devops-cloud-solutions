import unittest

from solution import (
    Service,
    StartupCycle,
    UnknownDependency,
    cold_start_plan,
    naive_release_check,
    simulate_start,
)


def service(name: str, *needs: str, saved_copy: tuple[str, ...] = ()) -> Service:
    return Service(name, frozenset(needs), frozenset(saved_copy))


def platform(config_saves_dns: bool = False) -> list[Service]:
    """config needs dns, dns needs login, login needs config; the shop needs them all."""
    saved_copy = ("dns",) if config_saves_dns else ()
    return [
        service("storage"),
        service("config", "storage", "dns", saved_copy=saved_copy),
        service("dns", "login"),
        service("login", "config"),
        service("shop", "config", "dns", "login"),
    ]


class ReproduceProblem(unittest.TestCase):
    def test_restarting_one_service_at_a_time_always_works(self):
        self.assertTrue(naive_release_check(platform()))

    def test_after_a_power_cut_only_storage_starts(self):
        self.assertEqual(simulate_start(platform(), already_running=set()), {"storage"})


class FixFindTheCircle(unittest.TestCase):
    def test_circle_is_found_and_named_in_reading_order(self):
        with self.assertRaises(StartupCycle) as caught:
            cold_start_plan(platform())
        steps = str(caught.exception).split(" -> ")
        # The circle may be reported from any of its services.
        self.assertEqual(steps[0], steps[-1])
        self.assertEqual(set(steps), {"config", "dns", "login"})
        self.assertEqual(steps[steps.index("config") + 1], "dns")

    def test_service_that_needs_itself_is_a_circle(self):
        with self.assertRaisesRegex(StartupCycle, "dns -> dns"):
            cold_start_plan([service("dns", "dns")])

    def test_misspelled_dependency_is_reported(self):
        with self.assertRaisesRegex(UnknownDependency, "stroage"):
            cold_start_plan([service("storage"), service("config", "stroage")])


class FixBreakTheCircle(unittest.TestCase):
    def test_saved_dns_copy_lets_everything_start_from_zero(self):
        services = platform(config_saves_dns=True)
        everything = {"storage", "config", "dns", "login", "shop"}
        self.assertEqual(simulate_start(services, already_running=set()), everything)

    def test_plan_lists_the_waves_in_order(self):
        plan = cold_start_plan(platform(config_saves_dns=True))
        self.assertEqual(plan, [["storage"], ["config"], ["login"], ["dns"], ["shop"]])

    def test_independent_services_start_in_the_same_wave(self):
        plan = cold_start_plan([service("a"), service("b"), service("c", "a", "b")])
        self.assertEqual(plan, [["a", "b"], ["c"]])

    def test_no_services_need_no_plan(self):
        self.assertEqual(cold_start_plan([]), [])


if __name__ == "__main__":
    unittest.main()
