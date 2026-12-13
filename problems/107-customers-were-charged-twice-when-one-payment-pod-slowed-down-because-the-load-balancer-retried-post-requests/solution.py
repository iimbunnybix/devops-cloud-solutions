"""Load balancer retried timed-out POST requests and charged customers twice.

The reverse proxy in front of the payment service was configured to retry a
request on the next upstream after an error OR a timeout, for every HTTP
method. When one pod became slow, charges that it was still processing timed
out at the proxy and were re-sent to a healthy pod, so both pods charged the
card. The fix only retries when it is safe: connection failures (the request
never reached the pod) for any method, and timeouts or 5xx only for
idempotent methods.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

UPSTREAM_TIMEOUT_SECONDS = 3.0
MAX_TRIES = 2
IDEMPOTENT_METHODS = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}

CONNECT_ERROR = "connect_error"   # TCP connect refused: the pod saw nothing
TIMEOUT = "timeout"               # the pod got the request and may have acted on it
OK = "ok"


@dataclass
class Request:
    request_id: str
    method: str
    path: str


@dataclass
class PaymentLedger:
    """What the card network actually saw."""
    charges: dict[str, int] = field(default_factory=dict)

    def charge(self, request_id: str) -> None:
        self.charges[request_id] = self.charges.get(request_id, 0) + 1

    def duplicate_charges(self) -> int:
        """Requests that were charged more than once."""
        duplicates = 0
        for count in self.charges.values():
            if count > 1:
                duplicates += 1
        return duplicates


class Pod:
    """One payment pod. `slow_fraction` of its requests take longer than the proxy waits."""

    def __init__(self, name: str, ledger: PaymentLedger, rng: random.Random,
                 slow_fraction: float = 0.0, refuses_connections: bool = False):
        self.name = name
        self.ledger = ledger
        self.rng = rng
        self.slow_fraction = slow_fraction
        self.refuses_connections = refuses_connections

    def handle(self, request: Request) -> str:
        """Process a request and report what the proxy observes."""
        if self.refuses_connections:
            return CONNECT_ERROR
        # The charge happens even if the reply arrives after the proxy gave up.
        if request.method == "POST":
            self.ledger.charge(request.request_id)
        if self.rng.random() < self.slow_fraction:
            return TIMEOUT
        return OK


def naive_should_retry(request: Request, outcome: str) -> bool:
    """Original proxy config: retry any failure, any method (like proxy_next_upstream timeout)."""
    return outcome != OK


def safe_should_retry(request: Request, outcome: str) -> bool:
    """Fixed policy: only retry when a second attempt cannot repeat a side effect."""
    if outcome == OK:
        return False
    # The request never reached the pod, so sending it elsewhere is always safe.
    if outcome == CONNECT_ERROR:
        return True
    # After a timeout the pod may have acted; only idempotent methods may be repeated.
    return request.method in IDEMPOTENT_METHODS


class LoadBalancer:
    """Round-robin proxy that may retry on the next pod."""

    def __init__(self, pods: list[Pod], should_retry):
        self.pods = pods
        self.should_retry = should_retry
        self.next_index = 0

    def pick_pod(self) -> Pod:
        pod = self.pods[self.next_index % len(self.pods)]
        self.next_index += 1
        return pod

    def forward(self, request: Request) -> int:
        """Return the HTTP status the client receives."""
        outcome = CONNECT_ERROR
        for _ in range(MAX_TRIES):
            outcome = self.pick_pod().handle(request)
            if not self.should_retry(request, outcome):
                break
        if outcome == OK:
            return 200
        if outcome == TIMEOUT:
            return 504
        return 502


def checkout_traffic(should_retry, charge_count: int, seed: int,
                     third_pod_down: bool = False) -> tuple[PaymentLedger, dict[int, int]]:
    """Three pods, one degraded (30% of requests slow); optionally a third pod that is down."""
    rng = random.Random(seed)
    ledger = PaymentLedger()
    pods = [Pod("pay-0", ledger, rng),
            Pod("pay-1", ledger, rng, slow_fraction=0.3),
            Pod("pay-2", ledger, rng, refuses_connections=third_pod_down)]
    balancer = LoadBalancer(pods, should_retry)
    statuses: dict[int, int] = {}
    for index in range(charge_count):
        status = balancer.forward(Request(f"charge-{index}", "POST", "/charges"))
        statuses[status] = statuses.get(status, 0) + 1
    return ledger, statuses
