"""Static project-plan contract over sealed inventory and independently reviewed graph."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
from typing import Literal

MAX_MANIFEST = 32 * 1024 * 1024
MAX_FILES = 1024
MAX_ROWS = 50_000
MAX_TOTAL = 16 * 1024 * 1024
MAX_FILE = 256 * 1024
MAX_SPAN_BYTES = 128 * 1024 * 1024
HEX = re.compile(r"[a-f0-9]{64}")
ROLES = {"initializer", "declaration", "type", "resource", "interface"}
RELATIONS = {"initialize", "import", "call", "type", "resource", "interface", "export"}
DISPOSITIONS = {"runtime", "nonruntime", "evidence_only", "excluded"}
# These are coarse *static* inventory notices which a separately reviewed
# declaration/initializer proof may address. Dynamic imports, missing files,
# ambiguous resolution, cycles, syntax errors, etc. cannot be waived here.
REVIEWABLE = {"active_initializer", "definition_time_expression", "class_initializer",
              "unverified_import_member", "external_dependency"}


class PlanError(ValueError):
    """Malformed identity, scope or reviewed graph; do not produce a plan."""


def need(ok: bool, why: str) -> None:
    if not ok:
        raise PlanError(why)


def canonical_bytes(obj: object) -> bytes:
    return (json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("ascii")


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def is_hash(v: object) -> bool:
    return type(v) is str and HEX.fullmatch(v) is not None


def strict_object(rows):
    out = {}
    for k,v in rows:
        need(k not in out, "duplicate JSON key")
        out[k]=v
    return out


def parse_sealed(raw:bytes, checksum:str):
    need(type(raw) is bytes and 0<len(raw)<=MAX_MANIFEST and is_hash(checksum) and digest(raw)==checksum,
         "unreviewed or oversized input bytes")
    try:
        # NaN and Infinity are not canonical JSON.
        result=json.loads(raw,object_pairs_hook=strict_object,parse_constant=lambda k:invalid_constant(k))
    except (ValueError,UnicodeError,RecursionError) as err:
        raise PlanError("invalid sealed JSON") from err
    need(type(result) is dict,"sealed input must be an object")
    return result


def invalid_constant(_:str):
    raise PlanError("nonfinite JSON value")


def valid_path(s:object)->bool:
    return (type(s) is str and 0<len(s)<=512 and s.isascii() and all(33<=ord(c)<=126 for c in s)
            and "\\" not in s and ":" not in s and all(part not in ("",".","..") for part in s.split("/")))


def valid_selector(s:object)->bool:
    return (type(s) is str and 0<len(s)<=256 and s.isascii() and s.count(":")<=1 and
            all(p.isidentifier() for c in s.split(":") for p in c.split(".")))


def node_id(s:object)->bool:
    return (type(s) is str and 0<len(s)<=768 and s.isascii()
            and all(33<=ord(c)<=126 for c in s))


@dataclass(frozen=True,slots=True)
class ScopeRequest:
    mode: Literal["selected","whole"]
    roots: tuple[str,...]
    capture_scope: Literal["source-root","complete-project"]


@dataclass(frozen=True,slots=True,order=True)
class Blocker:
    code:str
    subject:str
    origin_id:str=""


@dataclass(frozen=True,slots=True)
class Coverage:
    snapshot_files_total:int
    snapshot_bytes_total:int
    classified_files:int
    files_outside_selected_closure:int
    inventory_declarations_total:int
    inventory_blocker_rows:int
    inventory_unique_blockers:int
    reviewed_inventory_unique_blockers:int
    outside_scope_inventory_unique_blockers:int
    selected_entrypoints_total:int
    selected_entrypoints_structurally_found:int
    project_entrypoints_total:int|None
    known_selected_nodes:int
    selected_closure_total:int|None
    selected_nodes_with_reviewed_origin:int
    project_required_nodes_total:int|None
    required_obligations:int
    passed_static_obligations:int


@dataclass(frozen=True,slots=True,order=True)
class StatusRow:
    subject:str
    stage:str
    state:Literal["static_evidence","blocked","not_run"]


@dataclass(frozen=True,slots=True)
class ProjectPlan:
    format:str
    plan_id:str
    inventory_sha256:str
    graph_sha256:str
    snapshot_sha256:str
    proof_artifact_sha256:tuple[str,...]
    mode:str
    capture_scope:str
    roots:tuple[str,...]
    all_declared_roots:tuple[str,...]|None
    required_nodes:tuple[str,...]
    obligations:tuple[StatusRow,...]
    blockers:tuple[Blocker,...]
    coverage:Coverage
    status:Literal["blocked","static_candidate"]
    runtime_verified:bool=False
    source_executed:bool=False
    target_executed:bool=False
    whole_project_complete:bool=False
    body_graph_completeness_independently_proved:bool=False
    limitations:tuple[str,...]=(
        "reviewed graph only; caller-supplied identity pins are not semantic proof",
        "omitted body edges outside the reviewed flow artifact are not independently detected",
        "no original initializer, source or target behavior has been executed by this planner",
    )

    def to_bytes(self)->bytes:
        return canonical_bytes(asdict(self))


def row_digest(row:dict)->str:
    return digest(canonical_bytes(row))


def source_origin(raw:bytes,span:list)->bool:
    if type(span) is not list or len(span)!=3:
        return False
    a,b,h=span
    return (type(a) is int and type(b) is int and 0<=a<=b<=len(raw)
            and is_hash(h) and digest(raw[a:b])==h)


def inv_origin(row:dict)->list:
    span=row["span"]
    return [span["byte_start"],span["byte_end"],span["sha256"]]


def choose_roots(request:ScopeRequest)->tuple[str,...]:
    need(type(request) is ScopeRequest and request.mode in ("selected","whole")
         and request.capture_scope in ("source-root","complete-project"),"invalid plan request")
    need(type(request.roots) is tuple and 1<=len(request.roots)<=64 and
         all(valid_selector(x) for x in request.roots) and len(set(request.roots))==len(request.roots),
         "invalid requested root set")
    return tuple(sorted(request.roots))


def inventory_indexes(inventory:dict, files:dict[str,bytes], verify_origin):
    need(inventory["schema_version"]==1 and inventory["migration_admitted"] is False
         and inventory["source_executed"] is False and inventory["translated"] is False,
         "unsupported source inventory")
    rows=inventory["files"]
    need(type(rows) is list and 1<=len(rows)<=MAX_FILES and type(files) is dict and len(files)==len(rows),
         "invalid or incomplete inventory")
    indexed={};modules={};ambiguous=set();total=0
    for f in rows:
        p=f["path"]
        need(valid_path(p) and p not in indexed and p in files,"invalid or duplicate source path")
        raw=files[p]
        need(type(raw) is bytes and len(raw)<=MAX_FILE and type(f["bytes"]) is int and
             f["bytes"]==len(raw) and f["sha256"]==digest(raw),"source bytes differ from inventory")
        total+=len(raw); need(total<=MAX_TOTAL,"source capture too large")
        indexed[p]=f
        if f["module"] is not None:
            m=f["module"]
            need(valid_selector(m) and ":" not in m,"malformed inventory module")
            if m in modules:
                ambiguous.add(m)
            modules[m]=p
    need(set(files)==set(indexed),"unaccounted source files")
    need(len({p.casefold() for p in indexed})==len(indexed),"case-colliding source paths")
    snapshot=json.dumps(sorted((p,f["sha256"],f["bytes"]) for p,f in indexed.items()),
                        ensure_ascii=True,separators=(",",":")).encode("ascii")
    need(digest(snapshot)==inventory["snapshot_sha256"],"inventory snapshot identity mismatch")
    declarations={};dupes=set()
    for d in inventory["declarations"]:
        key="decl:"+d["module"]+":"+d["name"]
        need(node_id(key) and d["path"] in indexed and verify_origin(d["path"],inv_origin(d)),
             "inventory declaration origin mismatch")
        if key in declarations:
            dupes.add(key)
        declarations[key]=d
    return indexed,modules,ambiguous,declarations,dupes,total


def exact_artifacts(graph:dict, supplied:dict[str,bytes], expected:tuple[str,...]):
    ids=graph["proof_artifacts"]
    need(type(ids) is list and 0<len(ids)<=MAX_FILES and all(is_hash(x) for x in ids)
         and len(set(ids))==len(ids),"invalid graph proof identifiers")
    need(type(expected) is tuple and len(expected)==len(set(expected)) and all(is_hash(x) for x in expected)
         and set(expected)==set(ids) and type(supplied) is dict and set(supplied)==set(ids),
         "missing independently pinned proof artifact identities")
    total=0
    for key in ids:
        raw=supplied[key]
        need(type(raw) is bytes and 0<len(raw)<=MAX_MANIFEST and digest(raw)==key,
             "proof artifact bytes do not match review identity")
        total+=len(raw)
        need(total<=2*MAX_MANIFEST,"proof artifact budget")
    return set(ids)


def parse_flow(graph,artifacts,roots,modules,indexed):
    key=graph.get("body_flow_proof")
    if key is None:
        return None
    need(key in artifacts,"body flow proof artifact missing")
    data=parse_sealed(artifacts[key],key)
    report=data.get("report",data)
    need(report.get("schema")=="python-static-body-plan/v1" and report.get("executable") is False,
         "unsupported body flow evidence")
    roots_expected={r.replace(":",".",1) for r in roots}
    need(set(report["roots"])==roots_expected,"flow roots differ from selected request")
    source_modules=set(report["body_modules"])
    need(source_modules<=set(modules) and len(source_modules)==len(report["body_modules"]),
         "unknown/duplicate flow module")
    file_rows={f["module"]:f for f in report["files"]}
    need(set(file_rows)==source_modules and len(file_rows)==len(report["files"]),"flow module identities incomplete")
    for mod in source_modules:
        file=indexed[modules[mod]]
        f=file_rows[mod]
        need(f["sha256"]==file["sha256"] and f["bytes"]==file["bytes"],"flow evidence from another source module")
    reachable=report["reachable"]
    need(type(reachable) is list and len(reachable)<=MAX_ROWS and len(reachable)==len(set(reachable)) and
         roots_expected<=set(reachable),"invalid reachable body evidence")
    reachable_set=set(reachable)
    links=report["edges"]
    need(type(links) is dict and set(links)==reachable_set,"missing reviewed body edge list")
    count=0
    for targets in links.values():
        need(type(targets) is list and len(targets)==len(set(targets)) and set(targets)<=reachable_set,
             "unknown reviewed call target")
        count+=len(targets)
        need(count<=MAX_ROWS,"reviewed call edge cap exceeded")
    # Verify the reviewed report's own structural closure. This cannot prove
    # that the upstream flow analysis discovered every possible runtime call.
    seen=set()
    pending=list(roots_expected)
    while pending:
        q=pending.pop()
        if q in seen:continue
        seen.add(q)
        pending.extend(links[q])
    need(seen==reachable_set,"flow reachable set differs from root closure")
    return report


def local_import_base(entry:dict)->str:
    if entry["level"]==0: return entry["requested"]
    source=entry["module"]
    package=source if entry["path"].endswith("/__init__.py") else source.rpartition(".")[0]
    parts=package.split(".") if package else []
    level=entry["level"]
    need(type(level) is int and 1<=level<=len(parts),"unresolved relative import")
    return ".".join(parts[:len(parts)-level+1]+([entry["requested"]] if entry["requested"] else []))


def verify_member_import(entry,modules,declarations,dupes):
    base=local_import_base(entry)
    need(base in modules and entry["members"],"member import target missing")
    for member in entry["members"]:
        dkey="decl:"+base+":"+member
        decl=declarations.get(dkey)
        child=base+"."+member
        resolved_decl=decl is not None and dkey not in dupes and decl["phase"]=="initializer"
        resolved_module=child in modules and child in entry["targets"]
        need(resolved_decl != resolved_module,"unknown or ambiguous imported member")


def import_execution_owners(entry,declarations,dupes):
    if entry["phase"]=="initializer":
        return ("module:"+entry["module"],)
    name=entry["owner"]
    need(entry["phase"]=="deferred" and valid_selector(name) and ":" not in name,
         "deferred import owner missing or ambiguous")
    owners=[]
    # A local class body runs in its enclosing execution context. Climb
    # through class declarations, but never through a function body: merely
    # defining a nested function does not execute its deferred imports.
    while True:
        key="decl:"+entry["module"]+":"+name
        decl=declarations.get(key)
        need(decl is not None and key not in dupes and decl["path"]==entry["path"],
             "deferred import owner missing or ambiguous")
        span=decl["span"];origin=entry["span"]
        need(span["byte_start"]<=origin["byte_start"]<origin["byte_end"]<=span["byte_end"],
             "deferred import outside owner origin")
        owners.append(key)
        if decl["kind"] in ("function","async_function"):
            return tuple(owners)
        need(decl["kind"]=="class" and decl["phase"]=="deferred" and "." in name,
             "deferred import owner missing or ambiguous")
        name=name.rpartition(".")[0]


def _build(inventory:dict, graph:dict, files:dict[str,bytes], request:ScopeRequest,
           inventory_sha256:str,graph_sha256:str,proof_bytes:dict[str,bytes],
           expected_proofs:tuple[str,...])->ProjectPlan:
    roots=choose_roots(request)
    need(graph["format"]=="reviewed-project-graph-v1" and graph["inventory_sha256"]==inventory_sha256,
         "reviewed graph belongs to different inventory")
    need(type(graph["roots"]) is list and tuple(sorted(graph["roots"]))==roots,"reviewed graph root set mismatch")
    for section in ("declarations","imports","blockers","entrypoints"):
        need(type(inventory[section]) is list and len(inventory[section])<=MAX_ROWS,"inventory rows exceeded")
    span_cache=set()
    charged_span_bytes=0
    def verify_origin(path,span):
        nonlocal charged_span_bytes
        if type(span) is not list or len(span)!=3 or type(span[0]) is not int or type(span[1]) is not int or not is_hash(span[2]):
            return False
        key=(path,*span)
        if key in span_cache: return True
        if not 0<=span[0]<=span[1]<=len(files[path]): return False
        charged_span_bytes+=span[1]-span[0]
        need(charged_span_bytes<=MAX_SPAN_BYTES,"distinct source span byte budget exceeded")
        if not source_origin(files[path],span): return False
        span_cache.add(key)
        return True
    indexed,modules,ambiguous,declarations,dupes,total=inventory_indexes(inventory,files,verify_origin)
    artifacts=exact_artifacts(graph,proof_bytes,expected_proofs)
    flow=parse_flow(graph,proof_bytes,roots,modules,indexed)
    source_prefix=graph.get("schema_path_prefix","")
    need(type(source_prefix) is str and (source_prefix=="" or
           (source_prefix.endswith("/") and valid_path(source_prefix[:-1]))),"invalid schema source prefix")
    schema_cache={}
    catalog=graph["declared_entrypoints"]
    if catalog is not None:
        need(type(catalog) is list and len(catalog)<=MAX_ROWS and all(valid_selector(x) for x in catalog)
             and len(catalog)==len(set(catalog)),"invalid project root catalog")
        catalog=tuple(sorted(catalog))
        need(set(roots)<=set(catalog),"requested root absent from declared catalog")
    nodes=graph["nodes"];links=graph["edges"]
    need(type(nodes) is list and len(nodes)<=MAX_ROWS and type(links) is list and len(links)<=MAX_ROWS,
         "graph node/edge cap exceeded")
    by_id={};by_module={}
    for n in nodes:
        key,role,path=n["id"],n["role"],n["path"]
        need(node_id(key) and key not in by_id and role in ROLES and path in indexed and
             verify_origin(path,n["span"]) and n["proof"] in artifacts,"bad reviewed graph node origin/proof")
        mod=indexed[path]["module"]
        if role=="initializer":
            need(mod is not None and key=="module:"+mod and n["span"]==[0,indexed[path]["bytes"],indexed[path]["sha256"]],
                 "initializer lacks exact module source")
            by_module[mod]=key
        elif role=="declaration":
            d=declarations.get(key)
            need(d is not None and key not in dupes and d["path"]==path and inv_origin(d)==n["span"],
                 "graph declaration differs from inventory")
            if flow is not None:
                need(n["proof"]==graph["body_flow_proof"],"declaration lacks reviewed body-flow proof")
        elif role=="type":
            need(mod is not None and key.startswith("type:"+mod+":") and n["span"][0]<n["span"][1],
                 "type evidence must have nonempty module-qualified origin")
            proof=n["proof"]
            if proof not in schema_cache:
                doc=parse_sealed(proof_bytes[proof],proof)
                need(doc.get("format")=="static-python-layout-v1" and doc.get("runtime_verified") is False,
                     "type evidence lacks independently pinned static schema")
                schema_cache[proof]=doc["definitions"]
            name=key.split(":",2)[2];qid=mod+"."+name
            definition=schema_cache[proof].get(qid)
            need(definition is not None and definition["name"]==qid and definition["path"]==source_prefix+path
                 and definition["kind"] in {"record","enum","alias"},
                 "type origin absent from reviewed schema")
            span=definition["span"]
            need(n["span"]==[span["start"],span["end"],span["sha256"]],"type origin differs from reviewed schema")
            if definition["kind"]!="alias":
                header=declarations.get("decl:"+mod+":"+name)
                need(header is not None and header["kind"]=="class" and
                     header["span"]["byte_start"]<=span["start"]<span["end"]<=header["span"]["byte_end"],
                     "nominal record/enum not bound to inventoried declaration")
        elif role=="resource":
            need(key=="resource:"+path,"resource identity mismatch")
        elif role=="interface":
            need(key.startswith("interface:"),"interface identity mismatch")
        by_id[key]=n
    adjacency={k:set() for k in by_id};seen_edges=set();unresolved={}
    for edge in links:
        a,b,kind=edge["from"],edge["to"],edge["kind"]
        need(a in by_id and kind in RELATIONS and (b is None or b in by_id),"unknown graph edge endpoint")
        ident=(a,b,kind)
        need(ident not in seen_edges,"duplicate graph edge")
        seen_edges.add(ident)
        if b is None:
            reason=edge.get("reason")
            need(type(reason) is str and 0<len(reason)<=1000,"unresolved edge lacks diagnostic")
            unresolved.setdefault(a,[]).append(row_digest(edge))
        else:
            adjacency[a].add(b)
    blockers=set()
    if flow is None:
        blockers.add(Blocker("body-closure-unproved","reviewed-graph"))
    else:
        decl_nodes={n["id"]:n for n in nodes if n["role"]=="declaration"}
        by_qid={k.split(":",2)[1]+"."+k.split(":",2)[2]:k for k in decl_nodes}
        need(set(by_qid)==set(flow["reachable"]),"selected declarations differ from reviewed flow closure")
        flow_modules={f["module"] for f in flow["files"]}
        need(all(indexed[n["path"]]["module"] in flow_modules for n in decl_nodes.values()),
             "flow function owner missing pinned file")
        expected_calls={(by_qid[q],by_qid[target],"call") for q,targets in flow["edges"].items() for target in targets}
        actual_calls={e for e in seen_edges if e[2]=="call" and e[1] is not None}
        need(expected_calls==actual_calls,"call graph differs from independently reviewed flow")
        if flow["blockers"]:
            blockers.add(Blocker("reviewed-flow-has-blockers","reviewed-graph"))
        # Bounded recursion is not a P0 capability. Kahn's residual can
        # include successors of cycles; conservatively block the closure.
        degree={k:0 for k in decl_nodes}
        call_next={k:set() for k in decl_nodes}
        for a,b,_ in expected_calls:
            degree[b]+=1;call_next[a].add(b)
        ready=[k for k,n in degree.items() if n==0]
        while ready:
            a=ready.pop()
            for b in call_next[a]:
                degree[b]-=1
                if degree[b]==0:ready.append(b)
        if any(degree.values()):
            blockers.add(Blocker("recursive-call-closure","reviewed-graph"))
    # Inventory-derived module initialization edges cannot be hidden by an
    # apparently smaller graph. Other body dependencies use reviewed flow.
    init_rows=inventory["graphs"]["initializer"]
    need(type(init_rows) is list and len(init_rows)==len(modules),"incomplete initializer inventory graph")
    init_graph={}
    for row in init_rows:
        m,targets=row["module"],row["targets"]
        need(m in modules and m not in init_graph and type(targets) is list and
             len(targets)==len(set(targets)) and all(t in modules for t in targets),
             "invalid initializer inventory edge")
        init_graph[m]=targets
    dispositions=graph["dispositions"]
    need(type(dispositions) is dict and set(dispositions)<=set(indexed)
         and all(x in DISPOSITIONS for x in dispositions.values()),"invalid file dispositions")
    imports_by_owner={}
    import_owner_rows=0
    external_imports_by_origin={}
    local_members_by_origin={}
    for entry in inventory["imports"]:
        if entry["phase"]=="deferred":
            need(entry["path"] in indexed and verify_origin(entry["path"],inv_origin(entry)),
                 "deferred import origin mismatch")
            for owner in import_execution_owners(entry,declarations,dupes):
                if owner in by_id:
                    import_owner_rows+=1
                    need(import_owner_rows<=MAX_ROWS,"deferred import owner index cap exceeded")
                    imports_by_owner.setdefault(owner,[]).append(entry)
        if entry["resolution"]=="external_dependency":
            key=(entry["path"],row_digest(entry["span"]))
            external_imports_by_origin.setdefault(key,[]).append(entry)
        elif entry["resolution"]=="local_member_unverified":
            key=(entry["path"],row_digest(entry["span"]))
            local_members_by_origin.setdefault(key,[]).append(entry)
    requested={}
    found={r["selector"]:r for r in inventory["entrypoints"]}
    for selector in roots:
        mod,sep,name=selector.partition(":")
        root="decl:"+mod+":"+name if sep else "module:"+mod
        entry=found.get(selector)
        if entry is None or entry["status"]!="syntax_found" or root not in by_id or mod in ambiguous:
            blockers.add(Blocker("missing-or-unproved-entrypoint",selector))
        else:
            requested[selector]=root
    scope_nodes=graph.get("scope_nodes",[])
    need(type(scope_nodes) is list and len(scope_nodes)<=MAX_ROWS and len(scope_nodes)==len(set(scope_nodes))
         and all(k in by_id for k in scope_nodes),"unresolved reviewed scope obligations")
    visited=set();pending=list(requested.values())+scope_nodes;current_modules=set()
    while pending:
        k=pending.pop()
        if k in visited: continue
        visited.add(k)
        node=by_id[k];path=node["path"];mod=indexed[path]["module"]
        if mod:
            first_module=mod not in current_modules
            current_modules.add(mod)
            if indexed[path]["parse_status"]!="parsed":
                blockers.add(Blocker("unparsed-required-source",path))
            if mod in ambiguous:
                blockers.add(Blocker("ambiguous-required-module",mod))
            init=by_module.get(mod)
            if init is None:
                blockers.add(Blocker("missing-initializer",mod))
            elif init!=k:
                pending.append(init)
            if first_module:
                for pkg in indexed[path]["package_initializers"]:
                    dep=by_module.get(pkg)
                    if dep is None: blockers.add(Blocker("missing-package-initializer",pkg))
                    else: pending.append(dep)
                for target in init_graph.get(mod,[]):
                    dep=by_module.get(target)
                    if dep is None: blockers.add(Blocker("unresolved-initializer-import",mod+":"+target))
                    else: pending.append(dep)
        for entry in imports_by_owner.get(k,[]):
            for target in entry["targets"]:
                dep=by_module.get(target)
                if dep is None: blockers.add(Blocker("unresolved-deferred-import",k+":"+target))
                else: pending.append(dep)
        if dispositions.get(path)!="runtime" and node["role"]!="interface":
            blockers.add(Blocker("required-source-not-runtime",path))
        for origin in unresolved.get(k,[]):
            blockers.add(Blocker("unresolved-edge",k,origin))
        pending.extend(adjacency[k]-visited)
    for p,r in indexed.items():
        role=dispositions.get(p)
        if role is None:
            blockers.add(Blocker("unknown-resource" if r["kind"]=="asset" else "unclassified-source",p))
        if role=="runtime" and r["kind"]=="asset" and "resource:"+p not in visited:
            blockers.add(Blocker("unproved-runtime-resource",p))
    # Exact inventory-row reviews may address only explicitly reviewable
    # shape/header notices, never unresolved semantic effects. The graph
    # itself is separately sealed; these references are not runtime evidence.
    inventory_blockers={row_digest(b):b for b in inventory["blockers"]}
    reviews={}
    review_rows=graph["reviewed_inventory_rows"]
    need(type(review_rows) is list and len(review_rows)<=MAX_ROWS,"invalid reviewed inventory rows")
    for item in review_rows:
        row_id,proof=item["row_sha256"],item["proof"]
        need(row_id in inventory_blockers and row_id not in reviews and proof in artifacts
             and inventory_blockers[row_id]["code"] in REVIEWABLE,"unreviewable/unknown inventory blocker")
        blocked=inventory_blockers[row_id]
        if blocked["code"]=="external_dependency":
            matches=external_imports_by_origin.get((blocked["path"],row_digest(blocked["span"])),[])
            need(bool(matches),"external dependency review lacks matching source import")
            for entry in matches:
                origin=inv_origin(entry)
                did="interface:"+entry["module"]+":"+entry["requested"]+":"+entry["span"]["sha256"]
                owner=import_execution_owners(entry,declarations,dupes)[-1]
                n=by_id.get(did)
                need(n is not None and n["role"]=="interface" and n["path"]==entry["path"]
                     and n["span"]==origin and did in adjacency.get(owner,()),
                     "external dependency review lacks bound interface edge")
        if blocked["code"]=="unverified_import_member":
            matches=local_members_by_origin.get((blocked["path"],row_digest(blocked["span"])),[])
            need(bool(matches),"member import review lacks matching source import")
            for entry in matches:
                verify_member_import(entry,modules,declarations,dupes)
        reviews[row_id]=proof
    requested_modules={s.partition(":")[0] for s in roots}
    outside_scope=0
    for rid,b in inventory_blockers.items():
        applies=(request.mode=="whole" or b["module"] in current_modules or b["module"] is None
                 or b["module"] in requested_modules)
        if applies and rid not in reviews:
            blockers.add(Blocker("inventory:"+b["code"],b.get("path") or b.get("module") or "inventory",rid))
        elif not applies:
            outside_scope+=1
    if request.mode=="whole":
        if request.capture_scope!="complete-project":
            blockers.add(Blocker("whole-capture-not-complete","capture"))
        if catalog is None:
            blockers.add(Blocker("unknown-project-entrypoints","entrypoints"))
        elif set(roots)!=set(catalog):
            blockers.add(Blocker("whole-root-catalog-not-covered","entrypoints"))
        # The current upstream inventory explicitly cannot prove complete
        # reachability, exports, external effects or initialization semantics.
        if inventory["reachability_complete"] is not True:
            blockers.add(Blocker("inventory-reachability-incomplete","inventory"))
        if any(v=="excluded" for v in dispositions.values()):
            blockers.add(Blocker("whole-scope-excludes-files","capture"))
        required_runtime={p for p,role in dispositions.items() if role=="runtime"}
        covered={by_id[k]["path"] for k in visited}
        for p in sorted(required_runtime-covered):
            blockers.add(Blocker("whole-runtime-file-not-covered",p))
        # P0 never certifies a closed complete project. A future separate
        # reviewed discovery proof must replace this limitation.
        blockers.add(Blocker("whole-discovery-proof-unavailable","project"))
    obligations=[]
    for k in sorted(visited):
        obligations.append(StatusRow(k,"reviewed-static-origin","static_evidence"))
        obligations.append(StatusRow(k,"runtime-equivalence","not_run"))
    for s in roots:
        obligations.append(StatusRow(s,"entrypoint", "static_evidence" if s in requested else "blocked"))
        obligations.append(StatusRow(s,"compare","not_run"))
    for b in sorted(blockers):
        obligations.append(StatusRow(b.subject,b.code+":"+b.origin_id,"blocked"))
    rows=tuple(sorted(set(obligations)))
    closure_total=None
    coverage=Coverage(len(indexed),total,len(dispositions),len(indexed)-len({by_id[k]["path"] for k in visited}),
                      len(inventory["declarations"]),len(inventory["blockers"]),len(inventory_blockers),
                      len(reviews),outside_scope,len(roots),len(requested),len(catalog) if catalog is not None else None,len(visited),closure_total,
                      len(visited),None,len(rows),sum(r.state=="static_evidence" for r in rows))
    summary={"mode":request.mode,"roots":roots,"capture_scope":request.capture_scope}
    identity=digest(canonical_bytes({"format":"python-project-plan-v1","inventory":inventory_sha256,"graph":graph_sha256,"scope":summary}))
    return ProjectPlan("python-project-plan-v1",identity,inventory_sha256,graph_sha256,
                       inventory["snapshot_sha256"],tuple(sorted(artifacts)),request.mode,request.capture_scope,roots,catalog,
                       tuple(sorted(visited)),rows,tuple(sorted(blockers)),coverage,
                       "blocked" if blockers else "static_candidate")


def build_plan(inventory_bytes:bytes,sources:dict[str,bytes],request:ScopeRequest,
               reviewed_graph_bytes:bytes,*,expected_inventory_sha256:str,
               expected_graph_sha256:str, reviewed_proof_artifacts:dict[str,bytes],
               expected_proof_sha256:tuple[str,...])->ProjectPlan:
    """Consume separately reviewed identity pins. Pure; no file/command execution."""
    need(type(sources) is dict and type(reviewed_proof_artifacts) is dict,"mutable input mapping type not admitted")
    sources=dict(sources)
    reviewed_proof_artifacts=dict(reviewed_proof_artifacts)
    inv=parse_sealed(inventory_bytes,expected_inventory_sha256)
    graph=parse_sealed(reviewed_graph_bytes,expected_graph_sha256)
    try:
        return _build(inv,graph,sources,request,expected_inventory_sha256,expected_graph_sha256,
                      reviewed_proof_artifacts,expected_proof_sha256)
    except (KeyError,TypeError,AttributeError,RecursionError,ValueError) as err:
        if isinstance(err,PlanError): raise
        raise PlanError("malformed inventory or graph") from err
