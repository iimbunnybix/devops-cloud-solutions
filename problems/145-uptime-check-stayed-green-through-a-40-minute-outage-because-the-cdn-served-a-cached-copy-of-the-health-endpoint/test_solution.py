import random
import unittest

from solution import (HEALTH_PATH, NONCE_HEADER, FakeCdn, FakeClock, OriginApp, Response,
                      came_from_origin_now, naive_check, verified_check)

CHECK_INTERVAL_SECONDS = 60
OUTAGE_START_SECONDS = 600
OUTAGE_LENGTH_SECONDS = 40 * 60


def green_checks_during_outage(fixed_app: bool, check, ignore_query: bool = False) -> int:
    """Run one check a minute for an hour; count 'up' results while the origin is down."""
    clock = FakeClock()
    origin = OriginApp(clock, fixed=fixed_app)
    cdn = FakeCdn(origin, clock, ignore_query=ignore_query)
    green = 0
    while clock.now < OUTAGE_START_SECONDS + OUTAGE_LENGTH_SECONDS:
        in_outage = clock.now >= OUTAGE_START_SECONDS
        origin.healthy = not in_outage
        if check(cdn) and in_outage:
            green += 1
        clock.advance(CHECK_INTERVAL_SECONDS)
    return green


def seeded_verified_check():
    rng = random.Random(7)
    return lambda cdn: verified_check(cdn, rng)


class ReproduceProblem(unittest.TestCase):
    def test_naive_check_stays_green_for_the_whole_40_minute_outage(self):
        self.assertEqual(green_checks_during_outage(False, naive_check), 40)

    def test_cdn_serves_cached_200_while_origin_is_down(self):
        clock = FakeClock()
        origin = OriginApp(clock, fixed=False)
        cdn = FakeCdn(origin, clock)
        cdn.get(HEALTH_PATH, {}, {})
        origin.healthy = False
        clock.advance(1200)
        response = cdn.get(HEALTH_PATH, {}, {})
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Age"], "1200")


class FixVerifiedCheck(unittest.TestCase):
    def test_verified_check_sees_every_minute_of_the_outage(self):
        self.assertEqual(green_checks_during_outage(True, seeded_verified_check()), 0)

    def test_nonce_alone_defeats_the_cache_even_before_the_app_is_fixed(self):
        # The old app never echoes the nonce, so the check fails closed.
        self.assertEqual(green_checks_during_outage(False, seeded_verified_check()), 0)

    def test_nonce_echo_catches_cdn_that_ignores_the_query_string(self):
        clock = FakeClock()
        origin = OriginApp(clock, fixed=False)
        cdn = FakeCdn(origin, clock, ignore_query=True)
        rng = random.Random(1)
        cdn.get(HEALTH_PATH, {"nonce": "old"}, {})
        origin.healthy = False
        self.assertFalse(verified_check(cdn, rng))

    def test_healthy_fixed_origin_passes(self):
        clock = FakeClock()
        cdn = FakeCdn(OriginApp(clock, fixed=True), clock)
        self.assertTrue(verified_check(cdn, random.Random(3)))

    def test_fixed_app_health_response_is_never_cached(self):
        clock = FakeClock()
        cdn = FakeCdn(OriginApp(clock, fixed=True), clock)
        cdn.get(HEALTH_PATH, {}, {})
        self.assertEqual(cdn.cache, {})

    def test_response_with_age_is_rejected(self):
        response = Response(200, {NONCE_HEADER: "abc", "Age": "5", "Date": "100"})
        self.assertFalse(came_from_origin_now(response, "abc", 100))

    def test_response_with_old_date_is_rejected(self):
        response = Response(200, {NONCE_HEADER: "abc", "Date": "10"})
        self.assertFalse(came_from_origin_now(response, "abc", 100))

    def test_response_without_date_is_rejected(self):
        response = Response(200, {NONCE_HEADER: "abc"})
        self.assertFalse(came_from_origin_now(response, "abc", 100))

    def test_wrong_nonce_is_rejected(self):
        response = Response(200, {NONCE_HEADER: "other", "Date": "100"})
        self.assertFalse(came_from_origin_now(response, "abc", 100))


if __name__ == "__main__":
    unittest.main()
