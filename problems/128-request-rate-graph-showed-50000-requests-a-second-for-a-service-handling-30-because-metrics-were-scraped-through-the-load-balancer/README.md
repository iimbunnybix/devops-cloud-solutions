# 128 · Request-rate graph showed 50,000 requests a second for a service handling 30, because metrics were scraped through the load balancer

## Problem
After the checkout service moved to a new cluster, its Prometheus scrape config was
pointed at the service's load-balancer address, `checkout.internal:9100`, to "keep it
simple". From then on the request-rate panel looked like a seismograph: steady traffic of
about 30 requests a second showed up as tens of thousands, the "traffic anomaly" alert
paged several times a day, and the autoscaler's custom metric, built on the same series,
kept the service at its maximum replica count. The cloud bill for the cluster tripled
before anyone connected the spikes to the scrape config.

## Root cause
Every instance keeps its **own** `requests_total` counter, which starts at zero when that
process starts. Scraping through the load balancer gives **one** series whose value comes
from whichever instance answered that scrape, so it jumps between unrelated numbers
(2,000,000, then 500,150, then 1,300 in the tests).

`rate()` and `increase()` assume a counter only goes up, and treat any drop as a process
restart: the new value is counted as all-new requests. Each switch to a younger instance
therefore adds hundreds of thousands of phantom requests. In the tests three instances at
10 requests/s each (30 in total) produce a rate of 51,746.5 per second.

## Solution
- **Scrape every instance as its own target**, using service discovery (Kubernetes pod or
  endpoint discovery, a Consul catalog, cloud instance discovery) instead of the
  load-balancer address. Each counter then has its own unbroken series.
- **Compute the increase per instance, then sum**: `sum(rate(requests_total[5m]))`, never
  `rate(sum(requests_total)[5m])`. Summing raw counters first would turn one real restart
  into a negative jump in the total.

In the tests the per-instance version reports exactly 30 requests a second, and a real
restart of one instance is still counted correctly.

## Trade-offs
- More targets means more series and more scrape connections; for tens or hundreds of
  instances that is normal for Prometheus.
- Instances that live for less than one scrape interval are invisible; very short-lived
  jobs should push their totals (for example to a Pushgateway) instead.
- Gauges scraped through a load balancer are just as wrong, only less visibly; a check in
  CI that rejects scrape targets matching load-balancer hostnames catches the mistake early.

## Run
```bash
python -m unittest -v test_solution.py
```
