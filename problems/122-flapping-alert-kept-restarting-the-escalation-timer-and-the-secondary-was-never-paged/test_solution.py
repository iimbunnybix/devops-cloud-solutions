import unittest

from solution import (REOPEN_WINDOW_SECONDS, SECONDS_PER_MINUTE, Escalator, NaiveEscalator,
                      run_flapping_outage)

KEY = "checkout-5xx"
OUTAGE_MINUTES = 60
FLAP_PERIOD_MINUTES = 5
RESOLVED_MINUTES = 1


def minutes(count: int) -> int:
    return count * SECONDS_PER_MINUTE


def replay(escalator) -> list[tuple[int, str]]:
    return run_flapping_outage(escalator, KEY, OUTAGE_MINUTES, FLAP_PERIOD_MINUTES, RESOLVED_MINUTES)


def recipients(pages: list[tuple[int, str]]) -> list[str]:
    return [who for _time, who in pages]


class ReproduceProblem(unittest.TestCase):
    def test_secondary_is_never_paged_during_an_hour_long_flapping_outage(self):
        self.assertNotIn("secondary", recipients(replay(NaiveEscalator())))

    def test_primary_is_paged_again_on_every_refire(self):
        self.assertEqual(recipients(replay(NaiveEscalator())), ["primary"] * 13)

    def test_steady_alert_does_escalate_so_only_flapping_hides_it(self):
        escalator = NaiveEscalator()
        escalator.trigger(KEY, 0)
        escalator.tick(minutes(15))
        self.assertEqual(recipients(escalator.pages), ["primary", "secondary"])


class FixAnchorEscalationToFirstTrigger(unittest.TestCase):
    def test_secondary_is_paged_15_minutes_after_the_first_trigger(self):
        pages = replay(Escalator())
        self.assertIn((minutes(15), "secondary"), pages)

    def test_manager_is_paged_after_30_minutes(self):
        pages = replay(Escalator())
        self.assertIn((minutes(30), "engineering-manager"), pages)

    def test_each_level_is_paged_exactly_once(self):
        self.assertEqual(recipients(replay(Escalator())),
                         ["primary", "secondary", "engineering-manager"])

    def test_acknowledgement_stops_escalation(self):
        escalator = Escalator()
        escalator.trigger(KEY, 0)
        escalator.acknowledge(KEY, minutes(3))
        escalator.trigger(KEY, minutes(5))
        escalator.tick(minutes(40))
        self.assertEqual(recipients(escalator.pages), ["primary"])

    def test_no_escalation_while_the_alert_is_resolved(self):
        escalator = Escalator()
        escalator.trigger(KEY, 0)
        escalator.resolve(KEY, minutes(10))
        escalator.tick(minutes(20))
        self.assertEqual(recipients(escalator.pages), ["primary"])

    def test_refire_after_a_pause_catches_up_to_the_due_level(self):
        escalator = Escalator()
        escalator.trigger(KEY, 0)
        escalator.resolve(KEY, minutes(10))
        escalator.trigger(KEY, minutes(16))
        escalator.tick(minutes(16))
        self.assertEqual(recipients(escalator.pages), ["primary", "secondary"])


class EdgeCases(unittest.TestCase):
    def test_refire_after_the_reopen_window_is_a_new_incident(self):
        escalator = Escalator()
        escalator.trigger(KEY, 0)
        escalator.resolve(KEY, minutes(5))
        later = minutes(5) + REOPEN_WINDOW_SECONDS + 1
        escalator.trigger(KEY, later)
        escalator.tick(later + minutes(14))
        self.assertEqual(escalator.pages, [(0, "primary"), (later, "primary")])

    def test_different_alerts_escalate_independently(self):
        escalator = Escalator()
        escalator.trigger("db-down", 0)
        escalator.trigger("disk-full", minutes(10))
        escalator.tick(minutes(15))
        self.assertEqual(escalator.pages[-1], (minutes(15), "secondary"))
        self.assertEqual(len(escalator.pages), 3)

    def test_escalation_stops_at_the_last_level(self):
        escalator = Escalator()
        escalator.trigger(KEY, 0)
        escalator.tick(minutes(500))
        escalator.tick(minutes(600))
        self.assertEqual(recipients(escalator.pages),
                         ["primary", "secondary", "engineering-manager"])


if __name__ == "__main__":
    unittest.main()
