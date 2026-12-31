# Execution and publication boundaries

**The prototype is not a sandbox.** A temporary directory, a subprocess timeout, Python isolated mode, a successful type check and a green test are not isolation. Use only a reviewed local fixture and a trusted, explicitly selected Blood toolchain. Do not run downloaded repositories or pull-request code on a personal computer with access to credentials. A missing toolchain must not trigger an automatic installer or be reported as a successful run.

## Why this matters

Source trees may contain untrusted code, symlinks, package lifecycle hooks, build scripts, configuration, test plugins and sensitive data. The compiler, generated executable and its dependencies are separate trust decisions. Success on one test case concerns outputs for that case, not action safety, universal equivalence or production readiness.

## Requirements before arbitrary projects

- Separate **fetch**, **static analysis**, **build**, **source observation** and **target observation**. Fetch public pins in a dependency-collection stage; validate their provenance and preserve upstream notices. No code execution merely to detect the project type. Do not evaluate program text or run installation hooks during scanning.
- Build/run on disposable, nonprivileged workers with deny-by-default network, no host devices/sockets, cloud metadata, tokens or SSH agents; mount input read-only, with separate bounded writable scratch. Enforce time, memory, process, file and output limits; terminate the whole job on a limit. A private loopback pair inside one disposable network namespace is appropriate for a local service fixture, not internet access. If these conditions are not available, mark execution **not run**.
- Treat paths, filenames, tool output and generated artifacts as data. Avoid shell interpolation and uncontrolled compiler/tool discovery. Refuse escaping links, pre-existing output collisions, special files, and writes outside designated scratch. Reject unsupported constructs before source execution. Never use real accounts, production services or customer workloads as benchmark fixtures.
- Isolate candidate runs from the oracle and its expected files. Keep target runs away from the original runtime, executable and source tree before calling anything a standalone cutover.
- For public CI, use minimal read permissions and pinned actions, no long-lived self-hosted runner for untrusted jobs, no credentials inherited at checkout, no privileged publishing in build jobs. Do not combine untrusted checkout with a privileged workflow trigger. [GitHub's secure-use guidance](https://docs.github.com/en/actions/reference/security/secure-use) explains why. Keep reporting/release credentials in a separate reviewed workflow and never execute submitted artifacts there.
- A public repository is not permission to relicense its code. Record the exact upstream commit, licence, notices and dependency obligations for every imported fixture, generated derivative and redistributed binary. Unknown or incompatible rights block redistribution. Minimize retained logs; publish hashes, statuses and safe synthetic counterexamples rather than command environments, absolute host paths, private code or raw sensitive inputs.

Execute only after these controls are independently verified. These requirements describe the future real-project runner, not protections the present CLI already provides.
