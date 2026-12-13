import random
import unittest

from solution import (CONNECT_ERROR, OK, TIMEOUT, LoadBalancer, PaymentLedger, Pod, Request,
                      checkout_traffic, naive_should_retry, safe_should_retry)

CHARGES = 1000
SEED = 107


def slow_then_healthy_balancer(should_retry) -> tuple[LoadBalancer, PaymentLedger]:
    """A slow pod first in rotation, then a healthy one."""
    ledger = PaymentLedger()
    rng = random.Random(0)
    pods = [Pod("slow", ledger, rng, slow_fraction=1.0), Pod("healthy", ledger, rng)]
    return LoadBalancer(pods, should_retry), ledger


def down_then_healthy_balancer(should_retry) -> tuple[LoadBalancer, PaymentLedger]:
    """A pod refusing connections first in rotation, then a healthy one."""
    ledger = PaymentLedger()
    rng = random.Random(0)
    pods = [Pod("down", ledger, rng, refuses_connections=True), Pod("healthy", ledger, rng)]
    return LoadBalancer(pods, should_retry), ledger


CHARGE = Request("charge-1", "POST", "/charges")


class ReproduceProblem(unittest.TestCase):
    def test_timed_out_charge_is_charged_again_on_the_next_pod(self):
        balancer, ledger = slow_then_healthy_balancer(naive_should_retry)
        self.assertEqual(balancer.forward(CHARGE), 200)
        self.assertEqual(ledger.charges["charge-1"], 2)

    def test_degraded_pod_causes_105_duplicate_charges_in_1000(self):
        ledger, statuses = checkout_traffic(naive_should_retry, CHARGES, SEED)
        self.assertEqual(ledger.duplicate_charges(), 105)
        self.assertEqual(statuses, {200: 1000})


class FixRetryOnlyWhenSafe(unittest.TestCase):
    def test_timed_out_charge_is_not_retried(self):
        balancer, ledger = slow_then_healthy_balancer(safe_should_retry)
        self.assertEqual(balancer.forward(CHARGE), 504)
        self.assertEqual(ledger.charges["charge-1"], 1)

    def test_no_duplicate_charges_with_a_degraded_pod(self):
        ledger, statuses = checkout_traffic(safe_should_retry, CHARGES, SEED)
        self.assertEqual(ledger.duplicate_charges(), 0)
        self.assertEqual(statuses, {200: 904, 504: 96})

    def test_refused_connection_is_still_retried_for_post(self):
        balancer, ledger = down_then_healthy_balancer(safe_should_retry)
        self.assertEqual(balancer.forward(CHARGE), 200)
        self.assertEqual(ledger.charges["charge-1"], 1)

    def test_pod_that_is_down_causes_no_errors_for_clients(self):
        _, statuses = checkout_traffic(safe_should_retry, CHARGES, SEED, third_pod_down=True)
        self.assertNotIn(502, statuses)

    def test_timed_out_get_is_retried(self):
        balancer, _ = slow_then_healthy_balancer(safe_should_retry)
        self.assertEqual(balancer.forward(Request("r1", "GET", "/charges/1")), 200)

    def test_patch_is_treated_as_not_idempotent(self):
        self.assertFalse(safe_should_retry(Request("r1", "PATCH", "/cards/1"), TIMEOUT))

    def test_successful_response_is_never_retried(self):
        self.assertFalse(safe_should_retry(Request("r1", "GET", "/"), OK))

    def test_connect_error_is_retried_for_any_method(self):
        self.assertTrue(safe_should_retry(CHARGE, CONNECT_ERROR))


if __name__ == "__main__":
    unittest.main()
