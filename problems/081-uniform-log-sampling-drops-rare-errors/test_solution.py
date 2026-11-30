import random
import unittest

from solution import (DEFAULT_SAMPLE_RATE, FIRST_SEEN_PER_WINDOW, LogLine, PrioritySampler,
                      estimated_count, message_template, naive_sample)


def busy_hour(seed: int = 5) -> list[LogLine]:
    """One hour of checkout logs: 100,000 INFO lines and 6 payment errors."""
    rng = random.Random(seed)
    lines = []
    for number in range(100_000):
        timestamp = number * 0.036
        lines.append(LogLine(timestamp, "INFO", f"GET /cart/{rng.randint(1, 99999)} 200 {rng.randint(3, 90)}ms"))
    for number in range(6):
        lines.append(LogLine(1000.0 + number * 60, "ERROR",
                             f"payment provider timeout order={70000 + number}"))
    lines.sort(key=lambda line: line.timestamp)
    return lines


def errors_in(lines):
    return [line for line in lines if line.level == "ERROR"]


class ReproduceProblem(unittest.TestCase):
    def test_uniform_one_percent_sampling_loses_every_payment_error(self):
        kept = naive_sample(busy_hour(), DEFAULT_SAMPLE_RATE, random.Random(1))
        self.assertEqual(errors_in(kept), [])

    def test_uniform_sampling_keeps_errors_only_by_luck(self):
        # Measured: 189 of 200 seeded runs lose all 6 errors (0.99**6 = 94%).
        runs_with_no_error = 0
        lines = busy_hour()
        for seed in range(200):
            if not errors_in(naive_sample(lines, DEFAULT_SAMPLE_RATE, random.Random(seed))):
                runs_with_no_error += 1
        self.assertGreater(runs_with_no_error, 100)


class FixPrioritySampling(unittest.TestCase):
    def setUp(self):
        self.sampler = PrioritySampler(random.Random(1))

    def test_every_error_is_kept(self):
        kept = [item.line for item in self.sampler.sample(busy_hour())]
        self.assertEqual(len(errors_in(kept)), 6)

    def test_volume_is_still_cut_by_about_the_sample_rate(self):
        kept = self.sampler.sample(busy_hour())
        self.assertLess(len(kept), 100_006 * 0.03)

    def test_first_lines_of_a_new_info_template_are_kept(self):
        lines = [LogLine(0.0, "INFO", "cache warmed in 12ms")] * 3
        self.assertEqual(len(self.sampler.sample(lines)), 3)

    def test_only_the_first_few_repeats_per_window_are_guaranteed(self):
        lines = [LogLine(1.0, "INFO", f"GET /cart/{number} 200") for number in range(1000)]
        kept = PrioritySampler(random.Random(1), rate=0.0001).sample(lines)
        self.assertEqual(len(kept), FIRST_SEEN_PER_WINDOW)

    def test_first_seen_counter_resets_in_the_next_window(self):
        lines = [LogLine(1.0, "INFO", "retrying 1")] * 10 + [LogLine(61.0, "INFO", "retrying 2")]
        kept = PrioritySampler(random.Random(1), rate=0.0001).sample(lines)
        self.assertEqual(kept[-1].line.timestamp, 61.0)

    def test_estimated_count_scales_sampled_lines_back_up(self):
        lines = busy_hour()
        kept = self.sampler.sample(lines)
        estimate = estimated_count(kept, message_template("GET /cart/1 200 5ms"))
        self.assertAlmostEqual(estimate, 100_000, delta=10_000)

    def test_level_names_are_matched_case_insensitively(self):
        decision = PrioritySampler(random.Random(1), first_seen=0).decide(LogLine(0, "error", "x"))
        self.assertIsNotNone(decision)

    def test_template_groups_lines_that_differ_only_in_ids(self):
        self.assertEqual(message_template("order 123 failed id=0xff 'a'"),
                         message_template("order 9 failed id=0x1 'bcd'"))

    def test_invalid_rate_is_rejected(self):
        with self.assertRaises(ValueError):
            PrioritySampler(random.Random(1), rate=0)


if __name__ == "__main__":
    unittest.main()
