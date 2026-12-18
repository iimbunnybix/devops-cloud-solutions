# 118 · p99 latency looked better than ever during an outage because instant errors were counted

## Problem
An online travel agency watches its search API with one main graph and one alert: the p99
latency of all requests, paging above 1 second.

One evening the database behind search became about three times slower. A circuit breaker
in the API opened, as designed, and started failing most requests immediately with
`503 Service Unavailable`. Customers saw "Something went wrong" on most searches. The
on-call engineer was not paged. The latency graph went **down**, and the team's status page,
which showed that graph, said everything was fine. The outage was reported by customers on
social media long before any alert fired.

The tests simulate 20,000 requests:

| | normal | outage |
|---|---|---|
| failed in 2 ms with 503 | 0% | 69.8% |
| p99 of **all** requests | 745 ms | **599 ms** |
| p99 of **successful** requests | 745 ms | **2,112 ms** |

The metric the alert used improved while every customer had a worse experience.

## Root cause
A percentile describes the shape of one distribution. Mixing two very different kinds of
request in it gives a number that describes neither:

- the failed requests took 2 ms, because failing fast is cheap;
- they filled the bottom of the distribution, so the 99th percentile of all requests moved
  down to about the 97th percentile of the successful ones.

The more requests failed, the better the latency looked. The alert was also the only signal,
so nothing at all watched the error rate.

The opposite also happens: requests that fail by timing out after 30 seconds make the
latency graph jump, sending engineers to look for slowness when the problem is failure.

## Solution
Measure the two things separately, as the "four golden signals" of the Google SRE book
recommend (latency of successful requests and errors as their own signal):

- **Latency** is the p99 of **successful** requests only. 4xx responses count as successful:
  the server did its job, and a client's bad request is not an outage.
- **Errors** are a ratio of 5xx responses to all requests, with the error latency shown on its
  own graph.
- **Page** if either is bad: success p99 above 1 s or more than 5% of requests failing.

In the outage simulation the fixed check pages on both: success p99 2,112 ms and 69.8% errors.
Normal traffic does not page.

## Trade-offs
- If almost every request fails, the success p99 is based on very few requests and is noisy;
  that is fine because the error alert has already fired. Do not page on latency from a
  handful of requests.
- Some teams prefer one combined SLI: "a request is good if it succeeded **and** took less than
  1 s". That avoids the mixing problem too, since a fast error is still bad, but it gives
  one number instead of telling you which of the two went wrong.
- Percentiles computed from histogram buckets (Prometheus `histogram_quantile`) need the same
  split: record successes and errors with a status label and filter on it.
- Load shedding (`429`, `503` returned on purpose) is an error from the user's point of view
  even though the server is "working as designed". Count it, or the graphs hide overload.

## Run
```bash
python -m unittest -v test_solution.py
```
