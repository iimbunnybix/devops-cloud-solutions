"""Uptime check that cannot be fooled by a CDN serving a cached health page.

The uptime checker requested https://shop.example/health through the CDN.
A "cache everything for an hour" CDN rule also covered /health, so when the
origin went down the CDN kept answering 200 from its cache and the check
stayed green for the whole 40-minute outage.

The fix has two halves. The app marks health responses
``Cache-Control: no-store`` and echoes a nonce it was sent. The checker
sends a fresh nonce in every request (a new cache key), asks for no-cache,
and only counts a response as healthy if it echoes that nonce, has no
``Age`` and a current ``Date``: proof that it came from the origin just now.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

HEALTH_PATH = "/health"
NONCE_PARAM = "nonce"
NONCE_HEADER = "X-Health-Nonce"
NONCE_BITS = 64
EDGE_TTL_SECONDS = 3600          # the CDN's "cache everything" rule
MAX_DATE_SKEW_SECONDS = 30       # how old an origin Date header may be
HTTP_OK = 200
HTTP_UNAVAILABLE = 503


class FakeClock:
    """Manual clock so tests control time."""

    def __init__(self) -> None:
        self.now = 0.0

    def advance(self, seconds: float) -> None:
        self.now += seconds


@dataclass
class Response:
    status: int
    headers: dict[str, str] = field(default_factory=dict)


# --- the origin application -------------------------------------------------------
class OriginApp:
    """The real service. ``healthy`` is flipped by tests to simulate the outage."""

    def __init__(self, clock: FakeClock, fixed: bool) -> None:
        self.clock = clock
        self.fixed = fixed
        self.healthy = True

    def handle(self, path: str, query: dict[str, str]) -> Response:
        """Answer /health; the fixed app forbids caching and echoes the nonce."""
        status = HTTP_OK if self.healthy else HTTP_UNAVAILABLE
        headers = {"Date": str(self.clock.now)}
        if self.fixed:
            headers["Cache-Control"] = "no-store"
            if NONCE_PARAM in query:
                headers[NONCE_HEADER] = query[NONCE_PARAM]
        return Response(status, headers)


# --- the CDN in front of it ---------------------------------------------------------
class FakeCdn:
    """A minimal edge cache: stores 200 responses for EDGE_TTL_SECONDS.

    Like many CDNs it ignores request Cache-Control headers, and it can be
    configured to leave the query string out of the cache key.
    """

    def __init__(self, origin: OriginApp, clock: FakeClock, ignore_query: bool = False) -> None:
        self.origin = origin
        self.clock = clock
        self.ignore_query = ignore_query
        self.cache: dict[str, tuple[float, Response]] = {}

    def cache_key(self, path: str, query: dict[str, str]) -> str:
        if self.ignore_query:
            return path
        return path + "?" + "&".join(f"{name}={query[name]}" for name in sorted(query))

    def get(self, path: str, query: dict[str, str], request_headers: dict[str, str]) -> Response:
        """Serve from cache while fresh, otherwise go to the origin."""
        key = self.cache_key(path, query)
        cached = self.cache.get(key)
        if cached is not None:
            stored_at, response = cached
            age = self.clock.now - stored_at
            if age < EDGE_TTL_SECONDS:
                headers = dict(response.headers)
                headers["Age"] = str(int(age))
                return Response(response.status, headers)
        response = self.origin.handle(path, query)
        cacheable = "no-store" not in response.headers.get("Cache-Control", "")
        if response.status == HTTP_OK and cacheable:
            self.cache[key] = (self.clock.now, response)
        return response


# --- the original checker -------------------------------------------------------------
def naive_check(cdn: FakeCdn) -> bool:
    """Original check: any 200 means the site is up."""
    return cdn.get(HEALTH_PATH, {}, {}).status == HTTP_OK


# --- the fixed checker ---------------------------------------------------------------
def new_nonce(rng: random.Random) -> str:
    """A random value per check; it changes the cache key and must come back."""
    return format(rng.getrandbits(NONCE_BITS), "016x")


def came_from_origin_now(response: Response, nonce: str, now: float) -> bool:
    """True only if the response is provably fresh from the origin."""
    # A cached copy cannot know the nonce we just made up.
    if response.headers.get(NONCE_HEADER) != nonce:
        return False
    # Age is added by caches; any value above zero means a stored copy.
    if int(response.headers.get("Age", "0")) > 0:
        return False
    date = response.headers.get("Date")
    if date is None or now - float(date) > MAX_DATE_SKEW_SECONDS:
        return False
    return True


def verified_check(cdn: FakeCdn, rng: random.Random) -> bool:
    """Healthy only if the origin itself answered 200 to this very request."""
    nonce = new_nonce(rng)
    response = cdn.get(HEALTH_PATH, {NONCE_PARAM: nonce}, {"Cache-Control": "no-cache"})
    if response.status != HTTP_OK:
        return False
    return came_from_origin_now(response, nonce, cdn.clock.now)
