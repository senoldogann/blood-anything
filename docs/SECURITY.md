# Execution and publication boundaries

**The prototype is not a sandbox.** A temporary directory, a subprocess timeout, Python isolated mode, a successful type check and a green test are not isolation. Use only a reviewed local fixture and trusted, explicitly selected source and Blood toolchains. Do not run downloaded repositories or pull-request code on a personal computer with access to credentials. A missing toolchain must not trigger an automatic installer or be reported as a successful run.

The process observer captures at most 64 KiB of stdout and 64 KiB of stderr,
independently, as the child runs. Output overflow, timeouts, incomplete pipe
closure or process-runner failures cannot become verified observations. The
observer attempts to terminate its newly created POSIX process group and reap
the direct child on failure; it cannot guarantee termination of descendants
that leave that group. Windows requires Python 3.12 nonblocking pipe support
and uses direct-child termination only; Windows behavior is not yet validated
by the Linux tests. These are capture and cleanup bounds, not a sandbox or
limits on files that a trusted compiler creates.

## Why this matters

Source trees may contain untrusted code, symlinks, package lifecycle hooks, build scripts, configuration, test plugins and sensitive data. The compiler, generated executable and its dependencies are separate trust decisions. Success on one test case concerns outputs for that case, not action safety, universal equivalence or production readiness.

## Current process environment boundary

The admitted source and native target observations use a minimal, deterministic environment rather than inheriting user credentials, PATH, preload variables or project configuration. Node and Rust parser executions have their own minimal environment; native Rust source compilation uses its separate trusted system linker path and optional explicitly configured loader search. Blood compilation preserves only the documented toolchain and conventional environment paths (`PATH`, home, temporary/cache/data/config locations, `BLOOD_STD_STORE`, `BLOOD_CC`, `BLOOD_CACHE_DIR`, and explicitly configured `LD_LIBRARY_PATH`/`DYLD_LIBRARY_PATH` for the trusted compiler/linker). Offline mode is forced; inherited preloads, arbitrary flags, unrelated environment variables and credentials are not forwarded. A controlled actual Linux test verifies that a harmless preload marker would execute if inherited, then confirms neither the closed-expression nor multi-case migration processes inherit it.

These policies improve the integrity of the constrained observations, not the trustworthiness of a hostile compiler or the isolation of an arbitrary program. Private snapshot and binary hash checks detect observed changes; they are not tamper-proof against hostile same-user access. The local runner still does not attest a target-only worker, deny network, or enforce aggregate resource limits.

## Requirements before arbitrary projects

- Separate **fetch**, **static analysis**, **build**, **source observation** and **target observation**. Fetch public pins in a dependency-collection stage; validate their provenance and preserve upstream notices. No code execution merely to detect the project type. Do not evaluate program text or run installation hooks during scanning.
- Build/run on disposable, nonprivileged workers with deny-by-default network, no host devices/sockets, cloud metadata, tokens or SSH agents; mount input read-only, with separate bounded writable scratch. Enforce time, memory, process, file and output limits; terminate the whole job on a limit. A private loopback pair inside one disposable network namespace is appropriate for a local service fixture, not internet access. If these conditions are not available, mark execution **not run**.
- Treat paths, filenames, tool output and generated artifacts as data. Avoid shell interpolation and uncontrolled compiler/tool discovery. Refuse escaping links, pre-existing output collisions, special files, and writes outside designated scratch. Reject unsupported constructs before source execution. Never use real accounts, production services or customer workloads as benchmark fixtures.
- Isolate candidate runs from the oracle and its expected files. Keep target runs away from the original runtime, executable and source tree before calling anything a standalone cutover.
- For public CI, use minimal read permissions and pinned actions, no long-lived self-hosted runner for untrusted jobs, no credentials inherited at checkout, no privileged publishing in build jobs. Do not combine untrusted checkout with a privileged workflow trigger. [GitHub's secure-use guidance](https://docs.github.com/en/actions/reference/security/secure-use) explains why. Keep reporting/release credentials in a separate reviewed workflow and never execute submitted artifacts there.
- A public repository is not permission to relicense its code. Record the exact upstream commit, licence, notices and dependency obligations for every imported fixture, generated derivative and redistributed binary. Unknown or incompatible rights block redistribution. Minimize retained logs; publish hashes, statuses and safe synthetic counterexamples rather than command environments, absolute host paths, private code or raw sensitive inputs.

Execute only after these controls are independently verified. These requirements describe the future real-project runner, not protections the present CLI already provides.
