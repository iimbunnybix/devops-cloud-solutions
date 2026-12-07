# 096 · The nightly "delete stale preview namespaces" script wiped twelve production services

## Problem
A platform team runs one Kubernetes cluster for per-pull-request preview
environments. Each PR gets a namespace (`pr-101`, `pr-102`, ...), and a small
ops script deletes every namespace older than 7 days, except the system ones.
Engineers also run it by hand from their laptops when the preview cluster
fills up.

One afternoon an engineer switched their shell to the `production` kube
context to debug a payments issue. An hour later, in the same terminal, they
ran the cleanup to make room for a preview. The script did exactly what it was
written to do in **whatever cluster the current context pointed at**. Every
production namespace was older than 7 days. In the reproduction, it deletes
**12 production namespaces** (payments, checkout, orders, auth, ...) and
spares only a namespace created 3 days earlier. Production was down until the
namespaces, their secrets and their config were rebuilt from Git and backups.

## Root cause
- **Implicit target.** The script never said which environment it meant. It
  inherited the target from mutable shell state (the current kube context,
  and the same applies to `AWS_PROFILE` or `gcloud config`), which the
  engineer had changed for an unrelated task.
- **No identity check.** Nothing compared the cluster the script was
  connected to with the cluster it was written for.
- **Destructive by default, with no limit.** No dry run, no confirmation, and
  no ceiling: 12 deletions went through as easily as the usual 4.

## Solution
`guarded_cleanup` in `solution.py` runs these checks before deleting anything:

1. **Explicit target.** `CleanupRequest` has no default environment. An empty
   one is refused.
2. **Verify live identity.** The cluster's reported name and cloud account
   must match the registry entry for that environment (`EXPECTED_IDENTITIES`,
   which is kept in code review). It checks what the cluster *is*, not what
   the context is *called*: a context named `preview` that points at
   production is refused.
3. **Dry run by default.** Without `dry_run=False` it only returns the plan.
4. **Cap.** If the plan has more than 10 deletions, the whole run is refused.
   Deleting "the first 10" of the wrong set would still be an outage.
5. **Typed confirmation for protected environments** (staging, production).
   The caller must type `delete <count> namespaces in <cluster>`. Because the
   text includes the count, a confirmation copied from an earlier, smaller run
   does not match.

In the tests, the production-context mistake is refused at step 2 and no
namespace is deleted. Even a deliberate production run with a correct
confirmation is refused by the cap (12 > 10).

## Trade-offs
- The identity registry has to be maintained. When a cluster or account is
  rebuilt, the cleanup refuses until someone updates the registry. That is
  annoying but safe.
- A guard inside one script does not protect against other scripts or a
  hand-typed `kubectl delete`. The structural fixes are **RBAC** (people and
  CI get no delete permission on production namespaces), keeping the
  preview cluster in a separate account that engineers' default credentials
  cannot reach, and admission policies that block namespace deletion in
  production.
- The selection rule ("older than 7 days and not a system namespace") is still
  broad. A positive marker is safer: delete only namespaces labelled as
  previews (for example with a PR number), so an unlabelled namespace is never
  a candidate (see 010 for TTL tags on cloud resources).
- A cap of 10 can block a legitimate big cleanup after a long weekend. Raise
  it for that run on purpose, after reading the dry-run output.

## Run
```bash
python -m unittest -v test_solution.py
```
