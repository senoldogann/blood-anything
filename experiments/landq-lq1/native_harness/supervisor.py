"""Approved target-only native subprocess supervisor (not invoked by static tests)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import selectors
import signal
import stat
import subprocess
import tarfile
import time

from harness import (ARCHIVE_SHA, ARCHIVE_SIZE, MAX_OUTPUT, HarnessRefusal,
                     StageResult, canonical, need, sha)

def digest_stream(f):
    h=hashlib.sha256()
    for b in iter(lambda:f.read(1024*1024),b""):
        h.update(b)
    return h.hexdigest()

def regular(path):
    need(stat.S_ISREG(path.lstat().st_mode),"Nonregular reviewed file")

def digest_path(path):
    regular(path)
    with path.open("rb") as f:
        return digest_stream(f)

def archive_names(root):
    """No extracted symlink or additional file can enter the verified release tree."""
    need(stat.S_ISDIR(root.lstat().st_mode),"Release root must be a real directory")
    found=set();pending=[root]
    while pending:
        for p in pending.pop().iterdir():
            mode=p.lstat().st_mode
            if stat.S_ISDIR(mode): pending.append(p)
            else:
                need(stat.S_ISREG(mode),"Nonregular extracted release entry")
                found.add(p.relative_to(root).as_posix())
    return found

def verify_toolchain(archive,release_root):
    """Read back exact official release bytes; no installation or network."""
    regular(archive)
    need(archive.stat().st_size==ARCHIVE_SIZE and digest_path(archive)==ARCHIVE_SHA,
         "Release archive does not match official immutable pin")
    found=archive_names(release_root)
    entries={}
    with tarfile.open(archive,mode="r:gz") as tar:
        for member in tar:
            p=PurePosixPath(member.name)
            need(not p.is_absolute() and ".." not in p.parts,"Invalid release path")
            if member.isdir(): continue
            need(member.isfile() and p.parts,"Unexpected release entry")
            name=p.as_posix()
            need(name in found and name not in entries,"Release extraction mismatch")
            actual=release_root.joinpath(*p.parts)
            regular(actual)
            need(actual.stat().st_size==member.size,"Release member size mismatch")
            stream=tar.extractfile(member)
            need(stream is not None,"Missing release member")
            with stream:
                expected=digest_stream(stream)
            need(digest_path(actual)==expected,"Release member byte mismatch")
            if member.mode & 0o111:
                need(actual.stat().st_mode & 0o100,"Executable release file lost executable bit")
            entries[name]={"size":member.size,"sha256":expected}
    need(set(entries)==found and "blood" in entries,"Release file inventory mismatch")
    store={k:v for k,v in entries.items() if k.startswith("std-store/")}
    need(store,"Pinned sealed std-store missing")
    return {"archive_sha256":ARCHIVE_SHA,"archive_bytes":ARCHIVE_SIZE,"compiler_sha256":entries["blood"]["sha256"],
            "std_store_files":len(store),"std_store_sha256":sha(canonical(store))}

def binary_evidence(path):
    regular(path)
    info=path.stat()
    need(info.st_mode & 0o100,"Native build is not executable")
    with path.open("rb") as f:
        h=f.read(20)
    need(len(h)==20 and h[:6]==b"\x7fELF\x02\x01" and int.from_bytes(h[18:20],"little")==62,
         "Build output is not Linux x86_64 ELF")
    return {"sha256":digest_path(path),"bytes":info.st_size,"format":"ELF64-x86_64"}

def run_bounded(stage,cwd,env):
    """Run a prevalidated exact argv with no shell, stdin, inherited environment or unbounded logs.

    A deadline covers exit and draining both pipes. On failure, terminate the
    launched process group, reap its leader and return only capped bytes for
    hashing by the evidence protocol. This is not a network sandbox.
    """
    payload=[bytearray(),bytearray()]
    try:
        proc=subprocess.Popen(stage.argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              shell=False,start_new_session=True,close_fds=True)
    except OSError:
        return StageResult("spawn-error",None,b"",b"")
    selector=selectors.DefaultSelector()
    deadline=time.monotonic()+stage.timeout_s
    status="ok"
    try:
        for i,stream in enumerate((proc.stdout,proc.stderr)):
            os.set_blocking(stream.fileno(),False)
            selector.register(stream,selectors.EVENT_READ,data=i)
        while selector.get_map() or proc.poll() is None:
            remain=deadline-time.monotonic()
            if remain<=0:
                status="timeout";break
            if not selector.get_map():
                try: proc.wait(timeout=remain)
                except subprocess.TimeoutExpired: status="timeout"
                break
            for key,_ in selector.select(remain):
                try: block=os.read(key.fileobj.fileno(),64*1024)
                except BlockingIOError: continue
                if not block:
                    selector.unregister(key.fileobj)
                    continue
                room=MAX_OUTPUT-sum(map(len,payload))
                payload[key.data].extend(block[:room])
                if len(block)>room:
                    status="output-limit";break
            if status!="ok": break
    except OSError:
        status="spawn-error"
    finally:
        if status!="ok":
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        for stream in (proc.stdout,proc.stderr):
            stream.close()
        selector.close()
        # A successfully completed target/driver has no background subprocess.
        try: proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            proc.wait(timeout=2)
            status="timeout"
    return StageResult(status,proc.returncode if status=="ok" else None,bytes(payload[0]),bytes(payload[1]))
