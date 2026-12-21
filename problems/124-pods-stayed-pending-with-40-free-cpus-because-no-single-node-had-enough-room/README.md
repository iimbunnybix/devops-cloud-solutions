# 124 · The rollout hung with "pending" pods although the dashboard showed 40 free CPUs

## Problem
A search team wanted to add 6 pods with 4 CPUs and 8 GiB each to a shared cluster. The
capacity dashboard showed 40 free CPUs and enough memory, so the release was approved. Not
one of the 6 pods started. They stayed "pending" and the release stopped halfway on the
evening before a sale.

The platform team suspected the scheduler and restarted it. That changed nothing.

## Root cause
The dashboard added up the free CPU of all 20 nodes. But a pod has to fit on **one** node,
and each node had only 2 CPUs left. The free capacity was real, but in pieces that were too
small. The number of 4-CPU pods that fit was **0**, not 10.

The same mistake is possible with two resources: one node has CPU left, another has memory
left, and the totals look fine.

## Solution
- `check_capacity` counts for each node how many pods of the wanted size fit, using CPU and
  memory together, and adds up those counts.
- It also reports the unusable CPU. For the 4-CPU pod that is all 40 CPUs. For a pod with half
  a CPU it is 0, so the answer always depends on the pod size.
- `extra_nodes_needed` says how many nodes to add: 2 new nodes with 16 CPUs for the 6 pods. It
  fails with a clear message if the pod would not even fit on an empty node.

## Trade-offs
- The calculation is exact for pods of one size. For a mix of sizes the order of placement
  matters, and this becomes a packing problem; a simulation with the real scheduler is better.
- It ignores rules such as taints, zones, affinity and volume limits, so the real number can
  be lower.
- More nodes are not the only way out. Moving small pods together (Kubernetes has a
  "descheduler" for this) or requesting less CPU per pod can free enough space.
- Show the dashboard value for a few typical pod sizes, for example "room for 4-CPU pods: 0",
  and set an alert on it.

## Run
```bash
python -m unittest -v test_solution.py
```
