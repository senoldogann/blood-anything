# Exact static schema-admission prerequisite

Before any attempt to run generated native code for this selected source slice,
recompute the reviewed gate:

```sh
cd schema_admission
python3 -B -m unittest -v test_admit
python3 -B admission.py | cmp - receipt.json
```

The pinned inputs are the exact reviewed schema extraction, flow inventory,
native declaration ABI and wire constructor-admission receipt. Reconstruct the
layout again from all five original UTF-8 files; no source files are imported.

A nonempty unknown eager diagnostic or dependency quarantine blocks this
candidate. The two explicitly reviewed unsupported declarations are identified
by exact source spans, reasons and hashes; neither is admitted as a native
type. They are never automatically re-approved for a changed capture. The
selected source/body closure must match the generated ABI exactly, and every
selected deferred constructor must match the independently reviewed wire guard
by exact method/class byte spans. The 34 fixture frames passed that static
guard pipeline; no constructor exception was observed by executing Python.

`static_candidate=true` permits consideration of an independently reviewed
native compile/differential experiment. It does NOT mean original import-time
behavior was executed, arbitrary Python projects are supported, compilation
succeeded or the generated project works. `runtime_verified` remains false.
