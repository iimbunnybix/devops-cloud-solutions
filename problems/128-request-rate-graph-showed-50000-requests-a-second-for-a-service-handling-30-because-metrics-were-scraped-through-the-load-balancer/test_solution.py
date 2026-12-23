import unittest

from solution import (SCRAPE_INTERVAL_SECONDS, Instance, checkout_fleet, counter_increase,
                      naive_rate_per_second, naive_scrape_through_load_balancer,
                      scrape_each_instance, total_rate_per_second)

SCRAPES = 21  # five minutes of 15-second scrapes
TRUE_RATE = 30.0


class ReproduceProblem(unittest.TestCase):
    def test_single_series_jumps_between_unrelated_counters(self):
        series = naive_scrape_through_load_balancer(checkout_fleet(), SCRAPES)
        self.assertEqual(series[:3], [2_000_000, 500_150, 1_300])

    def test_rate_through_the_load_balancer_is_wildly_wrong(self):
        series = naive_scrape_through_load_balancer(checkout_fleet(), SCRAPES)
        self.assertGreater(naive_rate_per_second(series), 1000 * TRUE_RATE)


class FixScrapeEachInstance(unittest.TestCase):
    def test_summed_per_instance_rate_matches_real_traffic(self):
        series = scrape_each_instance(checkout_fleet(), SCRAPES)
        self.assertEqual(total_rate_per_second(series), TRUE_RATE)

    def test_one_series_per_instance(self):
        series = scrape_each_instance(checkout_fleet(), SCRAPES)
        self.assertEqual(sorted(series), ["checkout-a", "checkout-b", "checkout-c"])

    def test_real_restart_of_one_instance_is_still_counted_correctly(self):
        fleet = [Instance("a", 100, 10)]
        series = scrape_each_instance(fleet, 3)
        series["a"].append(20)  # restarted, then served 20 requests
        self.assertEqual(counter_increase(series["a"]), 2 * 10 * SCRAPE_INTERVAL_SECONDS + 20)

    def test_instances_with_different_traffic_add_up(self):
        fleet = [Instance("busy", 0, 25), Instance("quiet", 9_999, 5)]
        self.assertEqual(total_rate_per_second(scrape_each_instance(fleet, 5)), 30.0)


class CounterIncrease(unittest.TestCase):
    def test_steady_counter_increase_is_the_difference(self):
        self.assertEqual(counter_increase([10, 20, 35]), 25)

    def test_drop_is_treated_as_a_restart_from_zero(self):
        self.assertEqual(counter_increase([1_000, 5]), 5)

    def test_single_sample_has_no_increase(self):
        self.assertEqual(counter_increase([42]), 0)


if __name__ == "__main__":
    unittest.main()
