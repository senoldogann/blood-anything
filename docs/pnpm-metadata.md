# Optional pnpm metadata inspection

This is a **metadata-only diagnostic** for real monorepos, not a package
manager, TypeScript converter, complete dependency proof, or working Blood
migration. It never runs project scripts, resolves dependencies against a
registry, downloads package code, imports the original application, invokes
Blood, or runs source/target tests.

The existing stdlib-only package, CLI, default dependencies and CI are
unchanged. Importing `blood_anything.pnpm_metadata` does not import YAML. The
optional explicit planning operation supports CPython 3.12 Linux x86_64 with
**PyYAML 6.0.5 and libyaml 0.2.6**, no parser fallback, no automatic
installation. Use a trusted isolated virtual environment and trusted Python
import path, not an original/untrusted checkout or arbitrary import hooks.
The guard checks the installed distribution's regular package file inside
that venv, the source-loader path, import spec origin and package search path
before any dynamic YAML import; it refuses a mismatched preloaded module too.
Version and origin checks do not cryptographically attest loaded code. Other
environments/versions fail closed. Version 6.0.5 is
selected because earlier parser releases have security fixes in this release
series. See [official release](https://github.com/yaml/pyyaml/releases/tag/6.0.5)
and [PyPI distribution](https://pypi.org/project/PyYAML/6.0.5/). The
distribution is pinned to one reviewed wheel SHA-256; a hash pin is not a
claim that the wheel was independently rebuilt from the signed source tag.

## Use

Create an isolated environment, only when this optional profile is wanted:

```sh
python3.12 -m venv .venv-pnpm-metadata
.venv-pnpm-metadata/bin/python -m pip --isolated install \
  --index-url https://pypi.org/simple --require-hashes --only-binary=:all: \
  --no-deps --disable-pip-version-check -r requirements-pnpm-metadata.txt
.venv-pnpm-metadata/bin/python -B -m unittest discover -s tests_pnpm -v
```

The dependency must already be installed before inspection. The tests use only
authored metadata fixtures: no network or upstream package data is needed.

```python
from blood_anything.pnpm_metadata import plan_metadata, impacted_metadata

# The caller supplies canonical reviewed capture metadata and its independently
# approved SHA-256, plus exactly the captured path -> immutable bytes mapping.
plan_bytes = plan_metadata(capture_bytes, reviewed_capture_sha256, files)

# A conservative metadata impact hint, not permission to reuse prior
# candidates or execution evidence.
affected_paths = impacted_metadata(
    old_plan_bytes, reviewed_old_sha256, plan_bytes, reviewed_new_sha256
)
```

Both functions accept bytes/pins, not mutable cached proof objects. Plan output
is canonical newline-terminated JSON bytes; inspect it with `json.loads`.
Malformed or unsupported input raises `PlannerError`. The digest checks bind
bytes to the supplied pin; they do not themselves authenticate who reviewed
the capture. Do not treat an input inventory as proof of the complete source
tree.

### Capture schema

The caller supplies canonical JSON object bytes (UTF-8, sorted keys, compact
separators, ASCII escapes and one final newline):

- `schema`: `pnpm-reviewed-metadata-input-v1`
- `repo`: repository owner/name, `commit` and `tree`: exact 40-hex
  Git object IDs from the reviewed source inventory, `license`: provenance
  description, not legal clearance.
- `capture_scope`: `reviewed-manifest-path-inventory`
- `excluded_prefixes`, `configuration_paths`: sorted unique path arrays
  recording excluded tree prefixes and unreviewed relevant configuration.
- `files`: sorted unique array of `{path, git_sha1, size}` entries, with
  regular relative paths, Git blob SHA-1 over exact byte length and content,
  and exact byte size.

The mapping must have exactly the declared paths. Only root
`package.json`, `pnpm-workspace.yaml`, `pnpm-lock.yaml` and declared
nested `package.json` blobs are accepted; no scripts, original source,
package contents or file archives are read. Check the real tree and capture
coverage independently before using this metadata.

## What the plan establishes

- A bounded, duplicate-free structured parser with YAML tag/alias/anchor
  refusal, depth/event/byte budgets (8 MiB cumulative materialized blocker
  records, 32 MiB canonical plan output; not an operating-system memory
  bound) and separate boot/project v9.0 lock
  documents. Shared workspace lockfile mode, literal segments, segment
  wildcards, globstar and exclusion patterns are bounded. Unsupported patterns
  and ambiguous modes do not turn into complete proofs.
- Exact manifest-to-lock importer set evidence; observed explicit workspace
  links; catalog and direct override identity; exact package aliases
  (name and explicit literal version); snapshot keys, peer-context identities
  and recorded external edges. Qualified selector overrides are retained as
  evidence, **not evaluated**. Unknown selectors, mismatches and local/file
  dependencies remain explicit review work. A recorded snapshot link is not
  independent semver resolution or a verified installed dependency.
- Conditional export trees retain key/branch order. Per-package engine, CPU,
  OS, libc and binary-field metadata is preserved without asserting native
  capability. Scripts, patches, host/configuration, dynamic entrypoints,
  optional/native behavior and the unreviewed source tree remain blockers.
- Reverse workspace dependency traversal can suggest affected metadata paths
  only for a known manifest-local change on an otherwise unchanged graph. The
  sealed impact inputs must have consistent origins, types and recorded
  dependency links. Changed lock, workspace, source commit/tree, configuration,
  membership, graph or unexplained capture/output identities invalidate all
  conservatively. No candidate cache, source execution or prior evidence
  reuse is authorized.
- `dependency_completeness_verified`, `whole_project_complete`,
  `source_executed`, and `target_executed` are always false. There is no
  bridge to an unpublished controller, no executable scheduler or migration
  API, and no completion certificate.

Protocol documentation:
[pnpm workspace](https://pnpm.io/workspaces),
[catalogs](https://pnpm.io/catalogs),
[lockfile documents](https://pnpm.io/lockfile),
[lockfile format](https://pnpm.io/lockfile-format).
This supported grammar is intentionally narrower than the complete npm/pnpm
semantics.

## Historical large-project engineering evidence (not this release's test gold)

An earlier isolated prototype used exact metadata from
[pingdotgg/t3code](https://github.com/pingdotgg/t3code/tree/845c0654f4619daa7cc706b47bb4c8193bd8c5f7)
at commit `845c0654f4619daa7cc706b47bb4c8193bd8c5f7` / tree
`1bce95d7b495d108653008e2081cc415eea1fc62`. Root MIT
[notice](https://github.com/pingdotgg/t3code/blob/845c0654f4619daa7cc706b47bb4c8193bd8c5f7/LICENSE)
object: `55ee675bb1de9e580b69f3dd68684df2a4dffba7`. The capture
excluded reference snapshots and retained 65 package manifests, workspace YAML
and lock YAML (67 exact blobs, 1,304,073 bytes). Vendor notices were tracked
separately. The upstream capture and multi-megabyte generated plan are not
included in this repository.

The **historical prototype with PyYAML 6.0.3**, not the optional 6.0.5
profile here, observed 60 workspace importers, 208 exact workspace links,
826 declarations (560 non-dev), 610 external snapshot metadata links plus one
observed-only unresolved selector case, 7 file references, 2,676 project
package records, 2,681 snapshots and 5,466 recorded external edges. It also
recorded 17 boot package records/snapshots, 861 export descriptors plus 11
other entrypoint descriptors, and 62 patch keys. Seven repeated actual
metadata plans had identical bytes, median parse/plan/emit 492 ms, on the
recorded Linux x86_64 environment. This historical evidence concerns static
metadata planning only. No source, dependency or target runtime execution,
whole-project migration, new-version parser conformance, or speedup versus
a measured baseline is asserted.
