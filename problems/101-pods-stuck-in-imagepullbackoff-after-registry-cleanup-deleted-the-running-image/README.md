# 101 · Pods stuck in ImagePullBackOff during a node upgrade because the registry cleanup had deleted the image production was running

## Problem
A platform team runs a nightly job that cleans the company's container
registry to control storage costs: in each repository it deletes images
pushed more than 30 days ago, except the 10 newest. For months nobody
noticed anything. Then a routine node pool upgrade drained the nodes running
`billing-worker`, a stable service last deployed two months earlier. The
replacement pods could not pull their image (`manifest unknown`) and sat in
`ImagePullBackOff`. Invoices stopped going out. The on-call engineer tried
the deploy tool's "roll back" button, but the previous releases had been
deleted too. The service was down until someone rebuilt the old commit and
pushed it again, about two hours.

## Root cause
The retention rule looked only at the registry: push date and position in
the list. It had no idea which images were in use. A busy repository pushes
10 images in a few days, so for any service that is not redeployed often,
the image it is running falls out of the "10 newest" and past 30 days while
it is still serving traffic. Running pods hide the problem because the image
is cached on their nodes; it only shows up when a pod lands on a node
without the cache (node replacement, scale-out, eviction), which is usually
the worst moment.

## Solution
`select_for_deletion` in `solution.py` keeps the age rule but subtracts a
protected set:

1. **Everything running anywhere.** The job takes the image digests of all
   running workloads from every cluster and never deletes those.
2. **Rollback targets.** The current release and the 3 before it, from the
   deploy history, stay pullable.
3. **Fail closed.** If the inventory is missing for any expected cluster (an
   API timeout, a new cluster not yet wired in), nothing is deleted:
   a missing cluster looks exactly like "nothing runs there", which would
   make every image deletable.
4. **Match by digest, not tag.** Tags move (`latest`, a re-pushed `v1.4`);
   the digest is what a pod actually pulled.

In the tests, 20 images pushed every 5 days: the original rule deletes 10,
including the 61-day-old image production runs; the fixed rule keeps it and
the recent releases and still deletes the other old images.

## Trade-offs
- The inventory is a snapshot. A deploy of an old image between the
  inventory and the deletion can still race; run the two close together and
  keep a grace period (registries such as Harbor and ECR lifecycle policies
  can't see cluster usage at all, so this logic has to live in your job).
- Images used outside Kubernetes (batch jobs, CI, other clouds, customer
  environments) need their own inventory source, or a "keep" label.
- Protecting rollback targets keeps more storage; three releases per service
  is usually a small cost next to an outage.
- A softer alternative is two-phase deletion: mark candidates, alert if any
  is pulled during a quarantine week, then delete.

## Run
```bash
python -m unittest -v test_solution.py
```
