# Engineering rules

Blood Anything is an experimental migration and behavioral verification tool.
The next planned milestone is in [docs/ROADMAP.md](docs/ROADMAP.md); a planned
milestone is not a supported feature. Use English for code, documentation,
tests, commit messages and pull requests.

## Ownership

One coordinator owns scope, integration, status and release decisions. Six
specialties can work in parallel, with a named owner per change:

| Specialty | Responsibility |
| --- | --- |
| Architecture | Interfaces, boundaries, design decisions and integration plans |
| Upstream | Blood release/commit tracking, compiler compatibility and syntax |
| Semantics | Source adapters, typed lowering, emission and unsupported cases |
| Evidence | Independent expected results, differential tests and benchmarks |
| Release | CI, documentation, licenses, packaging and reproducible commands |
| Audit | Independent review of behavioral, security and claim correctness |

Assign tasks with explicit files and acceptance tests. Isolate concurrent
worktrees, or assign nonoverlapping paths in a shared tree. Only the coordinator
integrates; nobody overwrites another worker's edits or alters unrelated projects.

## Required cycle

1. Read the relevant contract, current implementation and tests. Run a baseline
   before changing existing behavior. Record the scope and expected result.
2. Write an independent failing test for the requested behavior; observe the
   intended failure. Make the smallest implementation change. Fix regressions
   rather than weakening assertions or modifying a holdout to match the output.
3. Run focused tests, then the entire suite from the repository root:

   ```sh
   python3 -m unittest discover -s tests -v
   ```

4. Review the diff, unsupported/error paths, and evidence. A reviewer who did
   not implement the change must repeat the claimed checks, including an
   adverse case. Record exact commands, exit results, tools, fixture identifiers
   and remaining blockers; do not claim a native pass from synthetic tests.
5. Update [README.md](README.md) only to reflect verified scope. Submit coherent
   changes through the repository's review process. No merge or release until
   independent review and required CI pass on the exact candidate.

## Non-negotiable boundaries

- Never imply universal equivalence, target-only execution or a speedup from
  incomplete tests. Every unsupported source construct must remain visible.
- Keep the supported Blood compiler immutable. Read current upstream release
  notes and changes; validate candidates before proposing a pin update. A new
  upstream tag must not silently change old receipts or the CI target.
- Follow the [architecture](docs/ARCHITECTURE.md),
  [benchmark protocol](docs/BENCHMARK.md) and
  [execution policy](docs/SECURITY.md). No credentials, real user data, arbitrary
  downloaded code execution or access to personal machines. Third-party code
  needs verified rights and notices. No implicit network installs in tests.
- Fail closed. Do not ignore exceptions, hide failures, reuse obsolete results
  or treat the source runtime as a verified Blood target.
- Preserve the scope of approvals. No package release, public promotional post,
  destructive migration, secret access or permission changes as side effects
  of routine development.
