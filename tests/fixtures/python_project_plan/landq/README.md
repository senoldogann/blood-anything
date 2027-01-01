# Landq project-plan fixture

This is static diagnostic evidence, not a migrated project or a runtime test.
The exact upstream source-root selection comes from
[senoldogann/landq](https://github.com/senoldogann/landq/tree/50a1921b5702da0e5eadf7767ff9c0642e196942),
commit 50a1921b5702da0e5eadf7767ff9c0642e196942, tree
cdd6aed7da75e57f553c87190f0de3995510a6b0. Upstream is Apache-2.0; the
verbatim LICENSE accompanies the 14 source/assets files (37,545 bytes).
source-tree.json records the 32 tracked upstream blobs; only the full
source-root subset and LICENSE are included here. The rest of the repository
is not captured. The files are read as inert bytes, never imported or run.

inventory.json is the frozen existing main inventory's complete source-root
report. reviewed-graph.json is a separately reviewed selected graph;
proofs/ contains the exact four source-bound static proof artifacts it
references. These proof bytes originated in the immutable
[LQ1 F2 experiment](https://github.com/senoldogann/blood-anything/tree/3643ad3d6618d90fa5d3c5fe1770febb5c47287a/experiments/landq-lq1),
but this fixture does not include that experiment's native generator,
driver, compiler runner, logs or benchmark receipts.

The production tests reproduce the inventory from the exact raw source
using the existing inventory module; the P0 plan is regenerated from the
frozen graph/proof artifacts and compared to independently reviewed
selected and whole diagnostic digests. The selected candidate has static
evidence for a limited reviewed graph; whole scope is blocked. Neither
proves graph completeness or source/native behavior. There is no
source/native execution or translation in these tests.
