# 106 · Re-running the provisioning script after a timeout created duplicate load balancers and doubled the bill

## Problem
A team stands up each customer environment with a Python script that calls
the cloud API: create a load balancer and a DNS record for the web tier, then
the same for the API tier. During a busy provider day, `create load balancer`
calls started timing out after 30 seconds. The runbook said "if the script
fails, run it again", so operators did, sometimes several times.

A month later the bill showed twice as many load balancers as environments.
Worse, some hostnames had two DNS records pointing at two different load
balancers, one of which had no healthy targets, so a share of customer
requests failed at random. Nobody could tell which copy was the "real" one.

## Root cause
The script issued blind `create` calls and never asked what already existed.
A timeout only means the *client* stopped waiting; the cloud had usually
finished creating the resource. In the replay (`test_solution.py`) the first
two runs each time out on their first create after the load balancer exists,
and the third run succeeds: the stack ends with **4** load balancers instead
of 2. Even a clean second run of the original script creates a full second
copy (8 resources instead of 4). Because nothing was tagged, the duplicates
could not be told apart from the originals afterwards.

This differs from a renamed resource being destroyed (035) or a stale saved
plan (053): those tools know what they own; this script had no idea at all.

## Solution
`solution.py` replaces "create" with "reconcile":

1. **`ownership_tags`** gives every resource two tags: the stack name and a
   stable logical id (`web-lb`). They are sent *in the same create call*, so
   even a create that times out leaves a resource the next run can find.
2. **`reconcile_one`** looks up resources by those tags and then:
   - none found: create it;
   - one found with the same settings: leave it (`unchanged`);
   - one found with different settings: report `drifted`, do not recreate;
   - more than one found: report `duplicated` and let a human pick which to
     delete, because the wrong guess could delete the copy taking traffic.
3. **`reconcile`** runs this for every desired resource, so the script can be
   re-run any number of times. With the same two timeouts, it takes 3 runs,
   makes **4** create calls and ends with exactly 2 load balancers and 2 DNS
   records; a further run creates nothing.

## Trade-offs
- Tag lookups are only as good as the tags. Resources created before the fix
  (or by hand) have no tags and are not adopted; they need a one-off import or
  cleanup, guided by the old resource list.
- Two copies of the script running at the same moment can both see "missing"
  and both create. APIs that accept a client token / idempotency key on create
  (several cloud providers do for some resources) close that gap; otherwise
  use a lock per stack.
- Tag-based listing on some providers is eventually consistent, so a lookup
  right after a create may miss it. A client token or a short wait-and-recheck
  helps.
- Infrastructure-as-code tools (Terraform, CloudFormation, Pulumi) do this
  bookkeeping with a state file or stack and are usually the better long-term
  answer; this is the minimum to make an existing script safe to re-run.

## Run
```bash
python -m unittest -v test_solution.py
```
