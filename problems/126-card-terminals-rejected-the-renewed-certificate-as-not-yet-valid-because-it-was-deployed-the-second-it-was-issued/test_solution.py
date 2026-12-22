import unittest

from solution import (
    BACKDATE_SECONDS,
    CERT_LIFETIME_SECONDS,
    MAX_CLIENT_CLOCK_SKEW_SECONDS,
    MIN_REMAINING_SECONDS,
    Certificate,
    client_accepts,
    count_rejecting_clients,
    earliest_safe_deploy_time,
    issue,
    naive_issue,
    naive_ready_to_deploy,
    ready_to_deploy,
    simulated_clock_offsets,
)

ISSUED_AT = 1_800_000_000.0
FLEET_SIZE = 2_000
FLEET_SEED = 11
FIVE_MINUTES = 5 * 60


def fleet() -> list[float]:
    return simulated_clock_offsets(FLEET_SIZE, FLEET_SEED)


class ReproduceProblem(unittest.TestCase):
    def test_old_gate_deploys_at_the_second_of_issuance(self):
        certificate = naive_issue("renewed", ISSUED_AT)
        self.assertTrue(naive_ready_to_deploy(certificate, ISSUED_AT))

    def test_most_terminals_reject_the_certificate_when_it_goes_live(self):
        certificate = naive_issue("renewed", ISSUED_AT)
        rejecting = count_rejecting_clients(certificate, ISSUED_AT, fleet())
        self.assertEqual(rejecting, 1675)

    def test_terminal_five_minutes_slow_sees_not_yet_valid(self):
        certificate = naive_issue("renewed", ISSUED_AT)
        self.assertFalse(client_accepts(certificate, ISSUED_AT - FIVE_MINUTES))


class FixBackdatedIssuance(unittest.TestCase):
    def test_backdated_certificate_is_accepted_by_every_terminal_at_once(self):
        certificate = issue("renewed", ISSUED_AT)
        self.assertEqual(count_rejecting_clients(certificate, ISSUED_AT, fleet()), 0)

    def test_backdating_keeps_the_expiry_date(self):
        certificate = issue("renewed", ISSUED_AT)
        self.assertEqual(certificate.not_after, ISSUED_AT + CERT_LIFETIME_SECONDS)
        self.assertEqual(certificate.not_before, ISSUED_AT - BACKDATE_SECONDS)

    def test_backdated_certificate_passes_the_gate_immediately(self):
        self.assertTrue(ready_to_deploy(issue("renewed", ISSUED_AT), ISSUED_AT))


class FixDeployGate(unittest.TestCase):
    def test_unbackdated_certificate_waits_for_the_skew_window(self):
        certificate = naive_issue("from-another-ca", ISSUED_AT)
        self.assertFalse(ready_to_deploy(certificate, ISSUED_AT))
        self.assertFalse(ready_to_deploy(certificate, ISSUED_AT + MAX_CLIENT_CLOCK_SKEW_SECONDS - 1))

    def test_unbackdated_certificate_deploys_after_the_skew_window(self):
        certificate = naive_issue("from-another-ca", ISSUED_AT)
        deploy_time = earliest_safe_deploy_time(certificate)
        self.assertTrue(ready_to_deploy(certificate, deploy_time))
        self.assertEqual(count_rejecting_clients(certificate, deploy_time, fleet()), 0)

    def test_nearly_expired_certificate_is_not_deployed(self):
        expires_soon = Certificate("old", ISSUED_AT - CERT_LIFETIME_SECONDS,
                                   ISSUED_AT + MIN_REMAINING_SECONDS)
        self.assertFalse(ready_to_deploy(expires_soon, ISSUED_AT))

    def test_certificate_with_just_enough_life_is_deployed(self):
        just_enough = Certificate("ok", ISSUED_AT - CERT_LIFETIME_SECONDS,
                                  ISSUED_AT + MIN_REMAINING_SECONDS + MAX_CLIENT_CLOCK_SKEW_SECONDS)
        self.assertTrue(ready_to_deploy(just_enough, ISSUED_AT))


if __name__ == "__main__":
    unittest.main()
