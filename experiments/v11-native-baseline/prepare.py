"""Static-only preparation of the exact V11 authored native-baseline driver.

No original source module, generated executable or Blood compiler is run here.
The produced driver is an authored instrumentation proposal requiring real
pinned compiler/hosted validation before it can supply any measurement claim.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys

BASE = "547c740d452408197af4dad8c4636418a0f28e589334e8dbccd2dba783466d69"
HEAD = "8f877de0e2ac9252738d86fc60509d247882e7af"
TREE = "8450fef1b3e9e37b14689c002664edd05ece406f"
LOCK = "f18384f20c3e5b30593fa6d9896fb8ab13e2fc6e1b66bc2d9f238062d089ddd4"
# Extra byte/path check of the prior integrity-pinned installed TS 6.0.3 package.
# The fresh npm ci lock integrity remains the primary installation authority.
TS_INVENTORY = (140, 15, 24346827,
    "7c60d9dc9ef76b020236d6948b9c087f9c7aac57dfe2a445f76faaab1c7d0da1",
    "cfc2a9c044660ed151a2f4fe0b8fb9e95944c8e2cca3f2f99408a3bd082ad7fa")

GOLD = "95e3186c353679ed99dfc432f5a50e26f9765ef65c0a10bbeb8441fb2b34b6d6"
PACKAGE = "21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79"
PINS = {
    "sum_squares.ts": ("615af5887a1cdbd9497918452e3ef501636936ba860626c36e561e075119e72c",
                       "a0de4013eed0c698cd78e866c82d7d48ac6ce5fdae3bc0cb70a56fe101d32c48",
                       1, 184, 64, 1000),
    "rolling.ts": ("1971f5f01b3c19d928106aa6b5f8c9667e7abb2b8a29c9640dc35f3ded666c3c",
                   "9c3b9219e704d57c88f0d1c7b77193ab914d20dc4289251eea80ca01d263dc0f",
                   0, 184, 16, 7),
    "count.ts": ("ecef04a7594d4102e858aa203f521548ae653b49e3c1e0b789000e8941567c41",
                 "7a0ef54da0bb2ad11ac8354a1f27caeab4e73f2339f4cc3639dbae3c980fad5a",
                 0, 184, 64, 9999),
    "scalar.ts": ("5826940dac626b7c82e70844f2402dc689de4eaaeb9d60ec7341a8dc823604d4",
                  "fd67d5f51fbfe35ecc9ad3bc542495d1db4190cbd742bf930956fc6edb35d828",
                  1, 55, None, 9999),
}
ITERATIONS = 20000
WARMUP = 2000


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def plain_directory(path: Path):
    try:
        mode=path.lstat().st_mode
    except OSError as error:
        raise ValueError(f"missing regular directory: {path.name}") from error
    if not stat.S_ISDIR(mode):
        raise ValueError(f"expected regular directory: {path.name}")


def read_regular(path: Path, limit: int) -> tuple[bytes, int]:
    # Linux hosted guard. No final symlink or FIFO traversal, even if a path
    # changed after inventory. Fresh owned checkout excludes hostile writers.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("unexpected file type or size")
        raw = stream.read(limit+1)
        if len(raw) != info.st_size or len(raw)>limit:
            raise ValueError("file changed while reading or exceeded bound")
    return raw, info.st_mode


def plain_component(path: str) -> bool:
    return all(part not in ("",".","..") and "\\" not in part and
               all(32<=ord(c)<=126 for c in part) for part in path.split("/"))


def regular_package_inventory(root: Path):
    plain_directory(root)
    files=[]; directories=[]
    stack=[root]
    total=0
    while stack:
        directory=stack.pop()
        for item in directory.iterdir():
            path=item.relative_to(root).as_posix()
            if not plain_component(path):
                raise ValueError("unexpected package path")
            mode=item.lstat().st_mode
            if stat.S_ISDIR(mode):
                directories.append(path); stack.append(item)
            elif stat.S_ISREG(mode):
                raw,_=read_regular(item,25*1024*1024-total)
                total+=len(raw);files.append((path,sha(raw)))
            else:
                raise ValueError("unexpected link or special package file")
            if len(files)>512 or len(directories)>128 or total>25*1024*1024:
                raise ValueError("package inventory exceeds reviewed limits")
    file_manifest="".join(f"{h}  {n}\n" for n,h in sorted(files)).encode()
    dir_manifest="".join(n+"\n" for n in sorted(directories)).encode()
    return len(files),len(directories),total,sha(file_manifest),sha(dir_manifest)


def unique_pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError("duplicate lockfile field")
        result[key]=value
    return result


def verify_npm_install(repo: Path):
    lock,_=read_regular(repo/"package-lock.json",4096)
    if sha(lock)!=LOCK: raise ValueError("pinned npm lock changed")
    outer=json.loads(lock,object_pairs_hook=unique_pairs)
    npm=repo/"node_modules"
    plain_directory(npm)
    if {p.name for p in npm.iterdir()}!={".package-lock.json",".bin","typescript"}:
        raise ValueError("unexpected npm installation entry")
    nested,_=read_regular(npm/".package-lock.json",4096)
    installed=json.loads(nested,object_pairs_hook=unique_pairs)
    expected_nested={**outer,"packages":{k:v for k,v in outer["packages"].items() if k}}
    if installed!=expected_nested:
        raise ValueError("installed npm metadata disagrees with pinned lock")
    bin_dir=npm/".bin";plain_directory(bin_dir)
    links={"tsc":"../typescript/bin/tsc","tsserver":"../typescript/bin/tsserver"}
    if {p.name for p in bin_dir.iterdir()}!=set(links):
        raise ValueError("unexpected npm bin entry")
    for name,target in links.items():
        path=bin_dir/name
        if not stat.S_ISLNK(path.lstat().st_mode) or os.readlink(path)!=target:
            raise ValueError("unexpected npm bin link")
    if regular_package_inventory(npm/"typescript")!=TS_INVENTORY:
        raise ValueError("TypeScript installation bytes/paths changed")


def git_read(repo: Path,*args: str) -> bytes:
    git=shutil.which("git")
    if not git: raise ValueError("trusted git unavailable")
    result=subprocess.run([str(Path(git).resolve()),"--no-replace-objects",*args],cwd=repo,check=False,
                          capture_output=True,timeout=5,
                          env={"PATH":"/usr/bin:/bin","LC_ALL":"C",
                               "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
                               "GIT_OPTIONAL_LOCKS":"0","GIT_TERMINAL_PROMPT":"0"})
    if result.returncode!=0 or result.stderr or len(result.stdout)>65536:
        raise ValueError("git identity query did not complete cleanly")
    return result.stdout


def verify_checkout(repo: Path, *, expected_head: str, expected_tree: str,
                    expected_manifest: str, expected_count: int, npm_installed: bool):
    repo=repo.absolute()
    if repo!=repo.resolve():
        raise ValueError("checkout path must not use a symlink or noncanonical component")
    plain_directory(repo)
    plain_directory(repo/".git")
    if not (re.fullmatch(r"[0-9a-f]{40}",expected_head) and
            re.fullmatch(r"[0-9a-f]{40}",expected_tree) and
            re.fullmatch(r"[0-9a-f]{64}",expected_manifest) and
            type(expected_count) is int and 1<=expected_count<=512 and
            type(npm_installed) is bool):
        raise ValueError("invalid expected checkout identity")
    if (git_read(repo,"rev-parse","--show-toplevel")!=os.fsencode(repo)+b"\n" or
            git_read(repo,"rev-parse","HEAD")!=expected_head.encode()+b"\n" or
            git_read(repo,"rev-parse","HEAD^{tree}")!=expected_tree.encode()+b"\n"):
        raise ValueError("expected exact immutable Git checkout")
    # Reject staged-only drift as well as worktree drift; do not invoke external
    # diff drivers/textconv or consume Git replacement objects.
    if git_read(repo,"diff","--cached","--quiet","--no-ext-diff","--no-textconv","--"):
        raise ValueError("unexpected staged Git difference")
    raw=git_read(repo,"ls-tree","-rz","--full-tree","HEAD")
    if not raw.endswith(b"\0"):
        raise ValueError("incomplete Git tree listing")
    expected={}; dirs=set()
    for entry in raw[:-1].split(b"\0"):
        match=re.fullmatch(rb"(100644|100755) blob ([0-9a-f]{40})\t([ -~]+)",entry)
        if not match:
            raise ValueError("Git tree contains non-regular or invalid path")
        mode,oid,path=match.groups()
        name=path.decode("ascii")
        if not plain_component(name) or name in expected or name.split("/")[0] in {".git","node_modules"}:
            raise ValueError("unexpected or duplicate Git path")
        expected[name]=(mode,oid)
        for parent in Path(name).parents:
            if parent!=Path("."):dirs.add(parent.as_posix())
    if len(expected)!=expected_count or set(expected)&dirs:
        raise ValueError("Git tree path count or shape changed")

    # Direct inventory, not git status/ignore rules or rglob filtering.
    seen=set(); seen_dirs=set(); stack=[repo]
    while stack:
        directory=stack.pop()
        for item in directory.iterdir():
            name=item.relative_to(repo).as_posix()
            mode=item.lstat().st_mode
            if name==".git":
                if not stat.S_ISDIR(mode): raise ValueError("nonregular Git metadata directory")
                continue
            if name=="node_modules" and npm_installed:
                if not stat.S_ISDIR(mode): raise ValueError("npm must be a regular directory")
                continue
            if name in dirs and stat.S_ISDIR(mode):
                seen_dirs.add(name);stack.append(item)
            elif name in expected and stat.S_ISREG(mode):
                seen.add(name)
            else:
                raise ValueError("unexpected checkout file, directory, link or special entry")
    if seen!=set(expected) or seen_dirs!=dirs:
        raise ValueError("tracked checkout paths incomplete")

    total=0; manifest=[]
    for name,(git_mode,oid) in sorted(expected.items()):
        data,mode=read_regular(repo/name,8*1024*1024-total)
        total+=len(data)
        if bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))!=(git_mode==b"100755"):
            raise ValueError("tracked executable mode changed")
        got=hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest().encode()
        if got!=oid:
            raise ValueError("tracked file bytes disagree with Git tree")
        manifest.append(f"{sha(data)}  {name}\n")
    if sha("".join(manifest).encode())!=expected_manifest:
        raise ValueError("tracked SHA256 manifest changed")
    if npm_installed:verify_npm_install(repo)


def exact_tree(repo: Path, *, npm_installed: bool):
    verify_checkout(repo,expected_head=HEAD,expected_tree=TREE,
                    expected_manifest=BASE,expected_count=262,npm_installed=npm_installed)


def formula(name: str, values: list[int]) -> int:
    if name == "sum_squares.ts":
        return sum(x ** 2 for x in values)
    if name == "rolling.ts":
        return sum(x * (1 << (len(values)-1-i)) for i, x in enumerate(values))
    if name == "count.ts":
        return len(values)
    if name == "scalar.ts":
        a, b = values
        return a*b+b
    raise ValueError("unapproved measurement fixture")


def checksum(name: str, values: list[int], maximum: int, count: int) -> int:
    # Independent host expectation, not the migration IR or generated kernel.
    if not values:
        return formula(name, []) * count
    return sum(formula(name, [i % (maximum+1), *values[1:]]) for i in range(count))


def selected_rows(fixture):
    rows = fixture["rows"]
    if "argc" in fixture:
        return sorted({0, len(rows)-1, next(i for i, r in enumerate(rows) if r[0] == ["9999", "9999"])})
    maximum, length = fixture["maximum"], fixture["max_vector_length"]
    wanted = [[], [str(maximum)], [str(maximum)] * length]
    # Frozen long asymmetric case catches tails/order. Keep exact source spellings.
    return sorted({next(i for i, r in enumerate(rows) if r[0] == x) for x in wanted} |
                  {next(i for i, r in enumerate(rows) if len(r[0]) == length and len(set(r[0])) > 1)})


def driver(name: str, root: int, maximum: int, length: int | None) -> str:
    scalar = length is None
    if scalar:
        args = "b: i32"
        setup = """
    if argv.len() != 2u64 { return unsupported()? }
    let .Some(a) = parse_arg(argv[0]) else { return unsupported()? }
    let .Some(b) = parse_arg(argv[1]) else { return unsupported()? }
    if a < 0i32 || a > 9999i32 || b < 0i32 || b > 9999i32 { return unsupported()? }
"""
        init = f"        let base = f{root}(a,b)?"
        callargs = "b"
        mutation = ""
        expected = "(replacement + 1i32) * b"
        generated_call = f"f{root}(replacement,b)?"
        warm_call = f"f{root}(1i32,2i32)"
        smoke_value = 4
        smoke_setup = ""
    else:
        args = "mut values: Vec<i32>, base: i32"
        callargs = "mut values, base"
        setup = f"""
    if argv.len() > {length}u64 {{ return unsupported()? }}
    // Capacity is harness setup, outside measured calls; generated CLI stays unchanged.
    let values: Vec<i32> = Vec.with_capacity<i32>(argv.len())
    for token in argv {{
        let .Some(value) = parse_arg(token) else {{ return unsupported()? }}
        if value < 0i32 || value > {maximum}i32 {{ return unsupported()? }}
        values.push(value)
    }}
"""
        init = f"        let base = f{root}(values)?"
        mutation = "        if values.len() > 0u64 { values.set(0u64, replacement)? }"
        generated_call = f"f{root}(values)?"
        smoke_setup = "    let v: Vec<i32> = [1i32,2i32]\n"
        warm_call = f"f{root}(v)"
        smoke_value = formula(name, [1,2])
        if name != "count.ts":
            args += ", initial: i32"
            callargs += ", initial"
            init += "\n        let initial: i32 = if values.len() == 0u64 { 0i32 } else { values[0u64] }"
        if name == "sum_squares.ts":
            expected = "if values.len() == 0u64 { base } else { base - initial * initial + replacement * replacement }"
        elif name == "rolling.ts":
            expected = "if values.len() == 0u64 { base } else { base - initial * weight + replacement * weight }"
            args += ", weight: i32"
            callargs += ", weight"
            init += "\n        let weight: i32 = 1i32\n        if values.len() > 1u64 { for _ in 1u64..values.len() { weight *= 2i32 } }"
        else:
            expected = "base"
    # Same generated private root, in a distinct file/entry of the same namespace.
    # No inlining attributes or overflow policy changes. Timing pass excludes
    # per-call counter reads; reporting is after the timed span.
    return f'''namespace migrant

priv fn baseline_pass({args}, repetitions: u64, count_allocs: bool) -> (u64,u64,u64,u64) fails {{std.NotFound}} {{
    let checksum: u64 = 0u64
    let allocations: u64 = 0u64
    let heap_bytes: u64 = 0u64
    let copies: u64 = 0u64
    for i in 0u64..repetitions {{
        let replacement = (i.black_box() % {maximum+1}u64).to_i32()
{mutation}
        let a = if count_allocs {{ std.perf.heap_allocs() }} else {{ 0u64 }}
        let h = if count_allocs {{ std.perf.heap_bytes() }} else {{ 0u64 }}
        let c = if count_allocs {{ std.perf.buffer_copies() }} else {{ 0u64 }}
        let result = {generated_call}
        if count_allocs {{
            allocations += std.perf.heap_allocs() - a
            heap_bytes += std.perf.heap_bytes() - h
            copies += std.perf.buffer_copies() - c
        }}
        let want: i32 = {expected}
        if result != want || result < 0i32 {{ fail std.NotFound {{}} }}
        checksum += result.black_box().to_u64()
    }}
    (checksum,allocations,heap_bytes,copies)
}}

pub fn baseline_kernel() -> u8 needs {{std.sys.Env,std.sys.Stdio}} fails {{std.sys.IoError}} {{
    let argv = std.os.args()
{setup}
    try {{
{init}
        let warm = baseline_pass({callargs}, {WARMUP}u64, false)?
        // Raw counters avoid holding a linear Span across a possibly failing
        // generated call. No printing or allocation instrumentation inside
        // the timing pass beyond these surrounding counter reads.
        let batch_a = std.perf.heap_allocs()
        let batch_h = std.perf.heap_bytes()
        let batch_c = std.perf.buffer_copies()
        let started = std.perf.now_ns()
        let measured = baseline_pass({callargs}, {ITERATIONS}u64, false)?
        let elapsed = std.perf.now_ns() - started
        let batch_allocs = std.perf.heap_allocs() - batch_a
        let batch_heap_bytes = std.perf.heap_bytes() - batch_h
        let batch_copies = std.perf.buffer_copies() - batch_c
        let counted = baseline_pass({callargs}, {ITERATIONS}u64, true)?
        if measured.0 != counted.0 {{ fail std.NotFound {{}} }}
        std.sys.Stdio.write_out("V11_BASELINE ${{base}} ${{warm.0}} ${{measured.0}} ${{counted.0}} ${{elapsed}} ${{batch_allocs}} ${{batch_heap_bytes}} ${{batch_copies}} ${{counted.1}} ${{counted.2}} ${{counted.3}}\\n")?
        0
    }} catch {{
        std.NotFound {{}} => {{
            std.sys.Stdio.write_err_bytes("baseline invariant violated\\n")?
            127
        }},
        _ => ?,
    }}
}}

test "baseline generated root smoke" {{
{smoke_setup}    let result = try {{ {warm_call}? }} catch {{ std.NotFound {{}} => -1i32 }}
    assert result == {smoke_value}i32
}}
'''


def prepare(repo: Path, output: Path):
    exact_tree(repo,npm_installed=True)
    if output.is_relative_to(repo) or output!=output.absolute() or output.parent.resolve()!=output.parent:
        raise ValueError("output must be an owned fresh canonical directory outside checkout")
    sys.path.insert(0, str(repo))
    from blood_anything.cli import MANIFEST, _run
    from blood_anything.typescript_data import TsDomain, decode_ts_data_response, check_ts_data
    from blood_anything.blood_ts_data_emit import emit_blood_ts_data
    from blood_anything.process_environment import runtime_environment
    raw_gold = (repo/"tests/fixtures/typescript-data/gold.json").read_bytes()
    if sha(raw_gold) != GOLD or sha(MANIFEST.encode()) != PACKAGE:
        raise ValueError("frozen fixture/target-manifest identity changed")
    node = shutil.which("node")
    if not node:
        raise ValueError("pinned Node unavailable")
    node = str(Path(node).resolve())
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    work = output/"parser"; work.mkdir()
    version = _run([node,"--version"], work, environment=runtime_environment())
    if (version.stdout,version.stderr,version.exit_code,version.error) != (b"v24.24.0\n",b"",0,None):
        raise ValueError("wrong Node version")
    records = []
    for fixture in json.loads(raw_gold)["fixtures"]:
        name = fixture["file"]
        raw_pin, gen_pin, root, count, length, maximum = PINS[name]
        path = repo/("examples/typescript-data" if name=="sum_squares.ts" else "tests/fixtures/typescript-data")/name
        raw = path.read_bytes()
        rows = fixture["rows"]
        if (sha(raw)!=raw_pin or fixture["source_sha256"]!=raw_pin or len(rows)!=count or
                fixture["maximum"]!=maximum or fixture.get("max_vector_length")!=length):
            raise ValueError("fixture identity/domain changed")
        if any(formula(name,[int(x) for x in args])!=want for args,want in rows):
            raise ValueError("independent gold disagreement")
        obs = _run([node,str(repo/"blood_anything/typescript_data_frontend.mjs")],work,raw,environment=runtime_environment())
        domain = TsDomain(fixture.get("argc"),maximum,length)
        program=decode_ts_data_response(obs,raw,fixture["function"],domain)
        proof=check_ts_data(program,domain)
        generated=emit_blood_ts_data(program,domain).encode()
        if sha(generated)!=gen_pin or program.root!=root:
            raise ValueError("generated Blood baseline drifted")
        clone_count=generated.count(b"p0.clone()")
        if clone_count != (0 if length is None else 1):
            raise ValueError("expected exactly one vector clone or scalar control")
        fixture_root=output/path.stem; fixture_root.mkdir()
        original=fixture_root/"original";original.mkdir()
        measured=fixture_root/"driver";measured.mkdir()
        for directory in (original,measured):
            (directory/"main.blood").write_bytes(generated)
            (directory/"package.blood").write_bytes(MANIFEST.encode())
        body=driver(name,root,maximum,length).encode()
        (measured/"baseline.blood").write_bytes(body)
        selection=[]
        for i in selected_rows(fixture):
            argv,value=rows[i]; values=[int(arg) for arg in argv]
            selection.append({"gold_index":i,"argv":argv,"warm_value":value,
                              "warm_checksum":checksum(name,values,maximum,WARMUP),
                              "checksum":checksum(name,values,maximum,ITERATIONS)})
        records.append({"fixture":name,"source_path":path.relative_to(repo).as_posix(),
                        "source_sha256":raw_pin,"generated_sha256":gen_pin,"package_sha256":PACKAGE,
                        "driver_sha256":sha(body),"root_ordinal":root,
                        "vector_clone_count":clone_count,"domain":{"arg_count":fixture.get("argc"),
                          "max_vector_length":length,"max_arg_value":maximum},"function":fixture["function"],
                        "proof":{"max_work":proof.max_work,"max_result_cells":proof.max_result_cells,
                          "max_output_bytes":proof.max_output_bytes},"gold_count":count,
                        "seed_count":fixture["seed_count"],"measurement_cases":selection})
    report={"scope":"static preparation only; no Blood execution or measurement",
            "base_manifest_sha256":BASE,"gold_sha256":GOLD,"node_pin":"24.24.0",
            "blood_pin":"0.0.28","warmup_iterations":WARMUP,"measured_iterations":ITERATIONS,
            "fixtures":records}
    (output/"plan.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="ascii")
    print(json.dumps({"fixtures":len(records),"plan_sha256":sha((output/"plan.json").read_bytes()),
                      "generated_artifacts":{r["fixture"]:r["generated_sha256"] for r in records}}))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--check-pre-npm",action="store_true")
    args=parser.parse_args()
    if args.check_pre_npm:
        if args.out is not None:parser.error("--check-pre-npm does not prepare artifacts")
        exact_tree(args.repo.absolute(),npm_installed=False)
        print("Exact pristine Git checkout before npm installation")
    else:
        if args.out is None:parser.error("--out is required")
        prepare(args.repo.absolute(),args.out.absolute())
