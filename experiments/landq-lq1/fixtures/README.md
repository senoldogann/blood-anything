# Landq LQ1: frozen static input and expectations

Source: [senoldogann/landq at 50a1921](https://github.com/senoldogann/landq/tree/50a1921b5702da0e5eadf7767ff9c0642e196942). Files in `upstream/` are verbatim; the original Apache-2.0 license is included. Only the five selected source files and three selected upstream test/scenario files are present, not the repository as a whole. The original source includes declarations beyond the admitted decision roots.

Run `python3 -B -I fixtures/test_fixture_identity.py -v` from the directory above `fixtures/`. This reads bytes and Python ASTs as data. It does **not** import landq, run the upstream tests, execute or translate the code, or exercise a merge queue. It needs no package install or network. Do not run generic test discovery over this fixture.

* `provenance.json` records the immutable commit, tree, per-file byte count, Git blob identifier and SHA-256. The tree contained 32 tracked blobs in all; only nine are vendored.
* `expectations.json` contains 34 literal argument/expected-result observations corresponding to 32 call sites in 16 of 17 upstream tests. A three-iteration window test has one call site and three observations. Its final window is asserted by upstream. The intermediate observations, as well as payloads on class-only upstream assertions, are explicitly marked. The file names the one excluded regex test.
* All `Change` records are included in full, including head, branch, base, fork, priority and the sorted file set. No number-only shortcut or approximate replay comparator is used here. Inputs and outputs are tagged JSON representations, not yet Blood values.

Passing these checks proves archive identity and fixture coverage, not source/native parity, generalized migration, speed or suitability for production. An isolated differential run must still independently obtain outputs on both sides.
