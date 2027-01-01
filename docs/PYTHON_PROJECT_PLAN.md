# Static Python project-plan diagnostic API (P0)

This standard-library diagnostic library combines the existing
[project inventory](PROJECT_INVENTORY.md) with a separately reviewed, exact
static body/schema graph. It does **not** translate a project, build Blood,
execute source or target, add a CLI command, or change any supported migration
profile or receipt. A static candidate is only an inspectable diagnostic
result over the supplied reviewed graph, not permission to compile or run.

## Public API

```python
from blood_anything.project_inventory import inventory_snapshot
from blood_anything.python_project import PlanError, ScopeRequest, build_plan
from blood_anything.python_project.plan import canonical_bytes

# Inputs are already captured and independently reviewed; no filesystem walk
# or project import occurs inside build_plan.
inventory = inventory_snapshot(captured_files, pinned_files, selected_roots,
                               revision=reviewed_revision)
plan = build_plan(
    canonical_bytes(inventory),
    captured_source_bytes_by_path,
    ScopeRequest("selected", selected_roots, "source-root"),
    reviewed_graph_bytes,
    expected_inventory_sha256=reviewed_inventory_digest,
    expected_graph_sha256=reviewed_graph_digest,
    reviewed_proof_artifacts=proof_bytes_by_sha256,
    expected_proof_sha256=reviewed_proof_digests,
)
print(plan.status)
```

All names above denote inputs supplied by the caller. The expected digests
must be independently reviewed, not obtained by blindly hashing the same
unreviewed data. Digests bind exact bytes; they do not prove semantic
correctness or authenticate a reviewer. ScopeRequest is immutable. A result
is an immutable ProjectPlan and to_bytes() emits canonical JSON.

- inventory_snapshot is the existing source analyzer. Source paths and
  selector identities are relative to its import root, e.g.
  module:declaration. build_plan consumes its canonical report and exact
  source bytes; it does not duplicate its parser or filesystem walker.
- The reviewed graph is a reviewed-project-graph-v1 artifact. Its root set,
  node spans, import/initializer edges, declaration call closure, nominal
  type origins, proof-artifact identities and runtime-file dispositions
  must bind the supplied inventory/source. A separate exact body-flow
  artifact is checked for its selected roots, declared reachable graph
  and callable edges. Missing edges, unresolved imports, cyclic selected
  calls, invalid spans, absent proof bytes and unreviewable blockers refuse
  or block the plan rather than silently increasing coverage.
- An explicit source-bound reviewed notice can address a coarse inventory
  finding within the selected static graph. Missing or ambiguous import
  members cannot be waived; an external dependency needs a reviewed
  interface identity and source import edge. Known resource and effect
  limitations stay visible. Missing initializer/module ownership or unknown
  declarations remain blockers.
  Deferred imports in local class bodies are attributed to the enclosing
  function and any reviewed enclosing classes, without treating nested
  function definitions as executed. Missing or ambiguous owner identities
  are refused, and the expanded owner index shares the report row limit.

A valid result status is static_candidate or blocked. Invalid identity,
malformed structure or exceeded limits raise PlanError. These are separate
from the existing migration CLI status/exit-code contract. A static candidate
does not establish graph completeness: omissions outside the independently
reviewed body-flow artifact are not independently detected. Unknown whole
project and selected closure denominators stay null. Whole-scope discovery
remains blocked in P0. The flags runtime_verified, source_executed,
target_executed, whole_project_complete and
body_graph_completeness_independently_proved are always false. A higher
static obligation count is not higher native coverage.

Limits: 1,024 captured files, 256 KiB/file, 16 MiB aggregate source, 50k
graph/report rows, 128 MiB distinctly hashed source-span bytes and bounded
proof artifact/canonical manifest sizes. These are input-analysis limits,
not resource isolation, arbitrary project support or runtime promises.

## Reproducible real-source diagnostic

The [Landq fixture](../tests/fixtures/python_project_plan/landq/README.md)
contains the exact 14 source-root files/assets (37,545 bytes) from the
user-owned Apache-2.0 project at commit
50a1921b5702da0e5eadf7767ff9c0642e196942. The original LICENSE and tree
provenance are preserved. The tests regenerate the existing inventory from
inert bytes and compare it with the independently reviewed inventory and
graph. The selected plan has 39 known reviewed nodes, 44/88 static
obligations, 100 reviewed coarse notices, 171 inventory notices outside
selected scope and nine files outside selected scope. The whole request is
blocked. Those figures are diagnostics, not migration coverage percentages.
No original source/test/initializer or generated program is run.

Reproduce the 20 synthetic/adversarial tests and three real-fixture
tests with the production module imports, without Blood:

```sh
python3 -m unittest discover -s tests -p 'test_python_project_plan*.py' -v
```

Existing migration commands and archived native results remain unchanged.
See [execution policy](SECURITY.md) for the separate requirements that any
future source/native observer must meet.
