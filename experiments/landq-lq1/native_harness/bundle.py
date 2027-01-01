"""Explicit experiment-only inventory and reviewed target package orchestration.

Freeze inventories authored scratch files and writes only the unreviewed lock.
Run is gated by a separately supplied audited lock digest. The user-owned
Python fixture is never imported or executed; it is not staged to the package.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import stat
import subprocess
import tarfile
import tempfile

from harness import (HERE,ROOT,HarnessRefusal,build_lock,verify_lock,output_receipt,
                     canonical,cases_and_gold,compare_target,safe_env,stages,
                     run_sequence,need,sha)
from supervisor import verify_toolchain,binary_evidence,run_bounded

# Explicit source paths for the data-only capture; excluded work logs, caches,
# benchmarks, probe files and unrelated code are not copied.
HOST_PATHS=(
    "fixtures/README.md","fixtures/provenance.json","fixtures/expectations.json",
    "fixtures/test_fixture_identity.py","fixtures/upstream/LICENSE",
    "fixtures/upstream/src/landq/__init__.py","fixtures/upstream/src/landq/core/__init__.py",
    "fixtures/upstream/src/landq/core/model.py","fixtures/upstream/src/landq/core/settle.py",
    "fixtures/upstream/src/landq/core/bisect.py",
    "fixtures/upstream/tests/__init__.py","fixtures/upstream/tests/scenarios.py",
    "fixtures/upstream/tests/test_settle.py",
    "schema/README.md","schema/extract.py","schema/layout.json","schema/check.py","schema/test_schema.py",
    "flow/README.md","flow/flow_plan.py","flow/capture.py","flow/plan.json","flow/test_flow.py",
    "wire/README.md","wire/codec.py","wire/lq_profile.py","wire/domain.py",
    "wire/run_static.py","wire/static-receipt.json","wire/run_admitted.py","wire/admitted-receipt.json",
    "wire/test_wire.py","wire/test_guards.py","wire/test_positions.py","wire/test_profile.py",
    "wire/test_real_wire.py","wire/test_admission.py","wire/test_admitted_receipt.py",
    "lower/lowering.py","lower/capture_lower.py","lower/ir.json","lower/static-receipt.json","lower/test_lower.py",
    "lower_decide/README.md","lower_decide/rich_lower.py","lower_decide/collections_ir.py",
    "lower_decide/capture_rich.py","lower_decide/typed.json","lower_decide/receipt.json",
    "lower_decide/test_rich.py","lower_decide/test_values.py",
    "native_schema/README.md","native_schema/emit.py","native_schema/check_native_schema.py",
    "native_schema/abi.json","native_schema/layout.blood","native_schema/test_emit.py",
    "schema_admission/README.md","schema_admission/admission.py","schema_admission/receipt.json",
    "schema_admission/test_admit.py",
    "native_functions/README.md","native_functions/render.py","native_functions/check_native_functions.py",
    "native_functions/functions.blood","native_functions/receipt.json","native_functions/test_render.py",
    "native_rich/README.md","native_rich/emit_rich.py","native_rich/capture_native.py",
    "native_rich/rich.blood","native_rich/native_receipt.json","native_rich/test_rich_native.py",
    "native_wire/README.md","native_wire/adapter.py","native_wire/test_adapter.py",
    "native_wire/serializer.blood","native_wire/driver.blood","native_wire/plan.json",
    "native_harness/README.md","native_harness/harness.py","native_harness/supervisor.py",
    "native_harness/bundle.py","native_harness/test_harness.py","native_harness/check_static.py",
    "native_harness/target-package.blood","native_harness/upstream-inputs.json",
    "native_harness/extra-inputs.json","native_harness/extra-gold.json",
)
TARGET_MAPPING={
    "package.blood":"native_harness/target-package.blood",
    "layout.blood":"native_schema/layout.blood",
    "functions.blood":"native_functions/functions.blood",
    "rich.blood":"native_rich/rich.blood",
    "serializer.blood":"native_wire/serializer.blood",
    "driver.blood":"native_wire/driver.blood",
}
LOCK_REL="native_harness/experiment-lock.json"

def read_relative(root,name):
    rel=Path(name)
    need(not rel.is_absolute() and ".." not in rel.parts,"Invalid reviewed relative path")
    path=root
    for part in rel.parts[:-1]:
        path=path/part
        need(stat.S_ISDIR(path.lstat().st_mode),"Unexpected directory or symlink")
    path=path/rel.parts[-1]
    need(stat.S_ISREG(path.lstat().st_mode),"Unexpected file kind")
    need(not path.stat().st_mode&0o111,"Unexpected executable input file")
    return path.read_bytes()

def selected():
    need(len(set(HOST_PATHS))==len(HOST_PATHS),"Duplicate reviewed host path")
    host={p:read_relative(ROOT,p) for p in HOST_PATHS}
    files={dest:host[src] for dest,src in TARGET_MAPPING.items()}
    return files,host

def verify_exact_experiment_tree():
    expected=set(HOST_PATHS)|{LOCK_REL}
    expected_dirs={p.as_posix() for name in expected for p in Path(name).parents}
    found=set();pending=[ROOT]
    while pending:
        d=pending.pop()
        need(stat.S_ISDIR(d.lstat().st_mode),"Experiment path is not a real directory")
        need(d.relative_to(ROOT).as_posix() in expected_dirs,"Unexpected experiment directory")
        for p in d.iterdir():
            mode=p.lstat().st_mode
            if stat.S_ISDIR(mode):pending.append(p)
            else:
                need(stat.S_ISREG(mode) and not(mode&0o111),"Unexpected experiment entry type")
                found.add(p.relative_to(ROOT).as_posix())
    need(found==expected,"Experiment inventory has missing or unexpected files")

def verify(reviewed,strict_tree=False):
    lockbytes=read_relative(ROOT,LOCK_REL)
    lock=json.loads(lockbytes)
    need(lockbytes==canonical(lock),"Noncanonical experiment lock")
    files,host=selected()
    verify_lock(lock,reviewed,files,host)
    if strict_tree:verify_exact_experiment_tree()
    return lock,files,host

def verify_package(pkg,files):
    need(stat.S_ISDIR(pkg.lstat().st_mode),"Target package directory not regular")
    need({p.name for p in pkg.iterdir()}==set(files),"Unexpected target package entry")
    for name,raw in files.items():
        need(read_relative(pkg,name)==raw,"Target package source changed")

def run_hosted(reviewed,archive,release_root,clang,work_root,receipt_path):
    """Call only after independently approved hosted workflow; not a sandbox."""
    need(platform.system()=="Linux" and platform.machine()=="x86_64","Reviewed target platform required")
    lock,files,host=verify(reviewed,strict_tree=True)
    release=verify_toolchain(archive,release_root)
    cases,gold=cases_and_gold()
    need(clang.is_absolute() and clang.is_file(),"Installed reviewed Clang path required")
    need(work_root.is_absolute() and work_root.is_dir(),"Prepared hosted scratch required")
    # Keep compiler cache outside the package root and TMPDIR; never copy raw fixtures.
    with tempfile.TemporaryDirectory(prefix="lq1-target-",dir=work_root) as tmp:
        work=Path(tmp);pkg=work/"pkg"
        for sub in ("pkg","home","tmp","cache","blood-cache"):
            (work/sub).mkdir()
        for name,raw in files.items():
            with (pkg/name).open("xb") as f:f.write(raw)
        output=work/"lq1-target"
        env=safe_env(work,release_root/"std-store",clang)
        invocation=stages(release_root/"blood",output)
        binary_identity={}
        def runner(stage):
            verify_package(pkg,files)
            if stage.name=="target":
                binary_identity.update(binary_evidence(output))
            observed=run_bounded(stage,pkg,env)
            verify_package(pkg,files)
            if stage.name=="target":
                need(binary_evidence(output)==binary_identity,"Target binary changed during execution")
            return observed
        result=run_sequence(invocation,runner,lambda r:compare_target(cases,gold,r))
        result.update(mode="approved-hosted-target-only",bundle_sha256=reviewed,release=release,
                      target_binary=binary_identity or None,
                      original_source_runtime="HOLD: not executed",
                      isolation="Hosted target-only process with scrubbed environment and package capability bounds; not an original-source sandbox.")
        # Verify the reviewed source and staged package file bytes were not modified.
        verify(reviewed,strict_tree=True)
        verify_package(pkg,files)
        evidence=canonical(result)
        with receipt_path.open("xb") as f:f.write(evidence)
        return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    cmd=p.add_subparsers(dest="cmd",required=True)
    cmd.add_parser("freeze")
    ck=cmd.add_parser("verify")
    ck.add_argument("reviewed_sha256")
    ck.add_argument("--strict-tree",action="store_true")
    rn=cmd.add_parser("run-approved-hosted")
    rn.add_argument("reviewed_sha256")
    for name in ("archive","release-root","clang","work-root","receipt"):
        rn.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    if a.cmd=="freeze":
        files,host=selected();lock=build_lock(files,host)
        raw=canonical(lock);(ROOT/LOCK_REL).write_bytes(raw)
        print(f"UNREVIEWED experiment lock: {len(host)} host files, {len(files)} target files; {sha(raw)}")
    elif a.cmd=="verify":
        _,files,host=verify(a.reviewed_sha256,a.strict_tree)
        print(f"Verified independently reviewed experiment lock; {len(host)} host files, {len(files)} target files")
    else:
        result=run_hosted(a.reviewed_sha256,a.archive,a.release_root,a.clang,a.work_root,a.receipt)
        # Receipt consists of fixed classifications, hashes and public case IDs only.
        print(canonical(result).decode("ascii"),end="")
        if not result["passed"]:raise SystemExit(1)

if __name__=="__main__":
    try:main()
    except HarnessRefusal as exc:
        # Fixed messages only; no raw output or caller paths.
        raise SystemExit("LQ1 harness refused: "+str(exc)) from None
    except (OSError,ValueError,TypeError,tarfile.TarError,subprocess.SubprocessError):
        raise SystemExit("LQ1 harness refused: prerequisite input or process supervision error") from None
