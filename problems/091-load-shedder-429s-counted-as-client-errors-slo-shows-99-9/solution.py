"""Availability SLI that hid an overload because every 4xx was called a "client error".

The checkout availability SLI excluded all 4xx responses from the count of
valid requests, on the idea that 4xx means "the client did something wrong".
But when the service is overloaded its own load shedder answers 429, and the
edge proxy logs 499 when a customer gives up after waiting too long. During
an overload where a third of checkouts failed, those responses vanished
from the SLI and the dashboard kept showing about 99.8%.

The fix classifies each response by WHO caused it, using the component that
produced it (a ``source`` field the gateway adds to every access-log line)
and how long the request had been waiting, instead of by status class alone.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

# Components that can produce a response, as written in the access log.
SOURCE_APP = "app"
SOURCE_LOAD_SHEDDER = "load_shedder"          # we refused work to protect ourselves
SOURCE_CLIENT_RATE_LIMIT = "client_rate_limit"  # one client went over its own quota
SOURCE_EDGE = "edge"                          # the edge proxy (logs 499, 504)

STATUS_TOO_MANY_REQUESTS = 429
STATUS_CLIENT_CLOSED = 499
FIRST_CLIENT_ERROR = 400
FIRST_SERVER_ERROR = 500
# A customer who closes the connection after waiting this long was failed by
# us; one who leaves sooner simply changed their mind.
SLOW_ENOUGH_TO_BLAME_US_MS = 5_000


class Verdict(Enum):
    """How one response counts towards the availability SLI."""
    GOOD = "good"
    BAD = "bad"
    EXCLUDED = "excluded"   # not a valid request for this SLI


@dataclass(frozen=True)
class Response:
    """One access-log line: status code, producing component, time waited."""
    status: int
    source: str
    duration_ms: int


@dataclass
class SliReport:
    """Totals for one evaluation period."""
    good: int = 0
    bad: int = 0
    excluded: int = 0

    def availability_percent(self) -> float:
        """Good requests as a percentage of valid (good + bad) requests."""
        valid = self.good + self.bad
        if valid == 0:
            return 100.0
        return 100.0 * self.good / valid


def naive_verdict(response: Response) -> Verdict:
    """Original rule: every 4xx is the client's fault and is excluded."""
    if response.status >= FIRST_SERVER_ERROR:
        return Verdict.BAD
    if response.status >= FIRST_CLIENT_ERROR:
        return Verdict.EXCLUDED
    return Verdict.GOOD


def _client_closed_verdict(response: Response) -> Verdict:
    """499: bad if the customer left because we were slow, else excluded."""
    if response.duration_ms >= SLOW_ENOUGH_TO_BLAME_US_MS:
        return Verdict.BAD
    return Verdict.EXCLUDED


def caused_by_verdict(response: Response) -> Verdict:
    """Fixed rule: decide by who caused the response, not by status class."""
    # Anything our own load shedder produced is a request we failed to serve,
    # whatever status code it was given.
    if response.source == SOURCE_LOAD_SHEDDER:
        return Verdict.BAD
    if response.status == STATUS_CLIENT_CLOSED:
        return _client_closed_verdict(response)
    if response.status >= FIRST_SERVER_ERROR:
        return Verdict.BAD
    is_quota_429 = response.source == SOURCE_CLIENT_RATE_LIMIT
    if response.status == STATUS_TOO_MANY_REQUESTS and not is_quota_429:
        # A 429 nobody can attribute to a per-client quota is assumed to be
        # ours: undercounting failures is the dangerous direction.
        return Verdict.BAD
    if response.status >= FIRST_CLIENT_ERROR:
        return Verdict.EXCLUDED
    return Verdict.GOOD


def evaluate(responses: list[tuple[int, Response]], rule) -> SliReport:
    """Apply ``rule`` to (count, response) groups and total the verdicts."""
    report = SliReport()
    for count, response in responses:
        verdict = rule(response)
        if verdict is Verdict.GOOD:
            report.good += count
        elif verdict is Verdict.BAD:
            report.bad += count
        else:
            report.excluded += count
    return report


# The overload hour, as (number of requests, example response) groups.
OVERLOAD_HOUR_REQUESTS = 120_000


def overload_hour() -> list[tuple[int, Response]]:
    """One hour of checkout traffic while the service sheds load."""
    return [
        (2_400, Response(422, SOURCE_APP, 40)),                 # bad card number etc.
        (1_200, Response(429, SOURCE_CLIENT_RATE_LIMIT, 2)),    # a scraper over quota
        (36_000, Response(429, SOURCE_LOAD_SHEDDER, 3)),        # shed by us
        (3_600, Response(499, SOURCE_EDGE, 12_000)),            # gave up after 12 s
        (600, Response(499, SOURCE_EDGE, 800)),                 # left after 0.8 s
        (120, Response(503, SOURCE_APP, 30)),
        (76_080, Response(200, SOURCE_APP, 900)),
    ]
