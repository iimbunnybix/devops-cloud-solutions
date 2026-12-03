import unittest

from solution import (FIXED_RULE, ORIGINAL_RULE, Alert, InhibitRule, alerts_to_notify,
                      lint_inhibit_rule)

STAGING_DOWN = Alert("ClusterUnreachable", {"cluster": "stg-1", "severity": "critical"})
STAGING_CRASHLOOP = Alert("PodCrashLooping", {"cluster": "stg-1", "severity": "warning"})
PROD_CHECKOUT_ERRORS = Alert("CheckoutErrorRate",
                             {"cluster": "prod-eu", "severity": "critical", "service": "checkout"})

# Minute by minute: staging is powered off for 45 minutes, and production
# checkout has a real incident from minute 10 to minute 40.
STAGING_OFF_MINUTES = range(0, 45)
PROD_INCIDENT_MINUTES = range(10, 40)


def firing_at(minute: int) -> list[Alert]:
    """Which alerts are firing in a given minute of the evening."""
    firing = []
    if minute in STAGING_OFF_MINUTES:
        firing += [STAGING_DOWN, STAGING_CRASHLOOP]
    if minute in PROD_INCIDENT_MINUTES:
        firing.append(PROD_CHECKOUT_ERRORS)
    return firing


def minutes_prod_incident_paged(rule: InhibitRule) -> int:
    """How many minutes of the prod incident actually reached on-call."""
    paged = 0
    for minute in range(60):
        if PROD_CHECKOUT_ERRORS in alerts_to_notify(firing_at(minute), [rule]):
            paged += 1
    return paged


class ReproduceProblem(unittest.TestCase):
    def test_staging_outage_mutes_the_whole_prod_incident(self):
        self.assertEqual(minutes_prod_incident_paged(ORIGINAL_RULE), 0)

    def test_only_the_cluster_alert_itself_pages(self):
        notified = alerts_to_notify(firing_at(20), [ORIGINAL_RULE])
        self.assertEqual(notified, [STAGING_DOWN])


class FixScopedInhibition(unittest.TestCase):
    def test_every_minute_of_the_prod_incident_pages(self):
        self.assertEqual(minutes_prod_incident_paged(FIXED_RULE), 30)

    def test_noise_from_the_unreachable_cluster_is_still_muted(self):
        notified = alerts_to_notify(firing_at(20), [FIXED_RULE])
        self.assertEqual(notified, [STAGING_DOWN, PROD_CHECKOUT_ERRORS])

    def test_source_alert_never_inhibits_itself(self):
        self.assertEqual(alerts_to_notify([STAGING_DOWN], [FIXED_RULE]), [STAGING_DOWN])

    def test_alerts_without_a_source_are_untouched(self):
        self.assertEqual(alerts_to_notify([STAGING_CRASHLOOP], [FIXED_RULE]), [STAGING_CRASHLOOP])

    def test_target_without_the_label_is_muted_by_source_without_it(self):
        # Alertmanager treats "missing on both" as equal; the lint flags it.
        global_down = Alert("ClusterUnreachable", {"severity": "critical"})
        probe = Alert("HomepageDown", {"severity": "critical"})
        self.assertEqual(alerts_to_notify([global_down, probe], [FIXED_RULE]), [global_down])


class LintInhibitRules(unittest.TestCase):
    def test_rule_without_equal_labels_is_flagged(self):
        problems = lint_inhibit_rule(ORIGINAL_RULE)
        self.assertEqual(len(problems), 1)
        self.assertIn("no 'equal' labels", problems[0])

    def test_scoped_rule_passes(self):
        self.assertEqual(lint_inhibit_rule(FIXED_RULE, firing_at(20)), [])

    def test_source_alert_missing_the_equal_label_is_flagged(self):
        unlabeled = Alert("ClusterUnreachable", {"severity": "critical"})
        problems = lint_inhibit_rule(FIXED_RULE, [unlabeled, PROD_CHECKOUT_ERRORS])
        self.assertEqual(problems, ["source alert ClusterUnreachable has no 'cluster' label"])


if __name__ == "__main__":
    unittest.main()
