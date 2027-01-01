"""Optional, static pnpm metadata planner; never installs or executes code.

The default package remains stdlib-only. The explicit planning operation
requires the separately pinned, supported optional parser profile.
"""
from collections import defaultdict, Counter
import hashlib
import fnmatch
import json
import posixpath
import re
import importlib
import importlib.metadata
import importlib.machinery
import importlib.util
from pathlib import Path
import stat
import sysconfig
import platform
import sys

MAX_INPUT=32*1024*1024
MAX_PLAN_BYTES=32*1024*1024
MAX_BLOCKER_BYTES=8*1024*1024
MAX_FILES=50_000
MAX_EDGES=200_000
DECLARATION_SECTIONS=("dependencies","devDependencies","optionalDependencies","peerDependencies")
LINK_SECTIONS=("dependencies","devDependencies","optionalDependencies")
HEX40=re.compile(r"[a-f0-9]{40}")
HEX64=re.compile(r"[a-f0-9]{64}")
NAME=re.compile(r"(?:@[a-zA-Z0-9_.-]+/)?[a-zA-Z0-9_.-]+")
VERSION=re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?")
PATH_PART=re.compile(r"[A-Za-z0-9_.@+-]+")
PROFILE="pnpm-metadata-planner-v1"
__all__=("PlannerError","plan_metadata","impacted_metadata")

def _installed_yaml_path():
    """Find the regular installed wheel package inside the trusted venv."""
    try:
        prefix=Path(sys.prefix).resolve(strict=True)
        base=Path(sys.base_prefix).resolve(strict=True)
        require(prefix!=base,"pnpm metadata requires a trusted isolated optional venv")
        dist=importlib.metadata.distribution("PyYAML")
        require(dist.version=="6.0.5" and dist.files is not None
                and any(str(f)=="yaml/__init__.py" for f in dist.files),
                "unverified optional PyYAML distribution")
        loc=Path(dist.locate_file("yaml/__init__.py"))
        require(stat.S_ISREG(loc.lstat().st_mode),"optional YAML package is not a regular file")
        path=loc.resolve(strict=True)
        roots={Path(sysconfig.get_path(k)).resolve(strict=True) for k in ("purelib","platlib")}
        require(any(root.is_relative_to(prefix) and path==root/"yaml"/"__init__.py" for root in roots),
                "unverified optional YAML distribution origin")
        return path
    except PlannerError:
        raise
    except (OSError,ValueError,TypeError,AttributeError,importlib.metadata.PackageNotFoundError):
        raise PlannerError("unverified optional YAML distribution origin") from None


def _verify_yaml_import_origin(expected):
    """Refuse a shadow module/package before importing it."""
    try:
        spec=importlib.util.find_spec("yaml")
        require(spec is not None and type(spec.loader) is importlib.machinery.SourceFileLoader
                and type(spec.origin) is str and Path(spec.origin).resolve(strict=True)==expected
                and Path(spec.loader.get_filename("yaml")).resolve(strict=True)==expected
                and spec.submodule_search_locations is not None
                and [Path(p).resolve(strict=True) for p in spec.submodule_search_locations]==[expected.parent],
                "untrusted optional YAML import origin")
        if "yaml" in sys.modules:
            loaded=sys.modules["yaml"]
            require(loaded is not None and type(getattr(loaded,"__file__",None)) is str
                    and Path(loaded.__file__).resolve(strict=True)==expected
                    and [Path(p).resolve(strict=True) for p in loaded.__path__]==[expected.parent],
                    "untrusted optional YAML import origin")
    except PlannerError:
        raise
    except (OSError,ValueError,TypeError,AttributeError,ImportError):
        raise PlannerError("untrusted optional YAML import origin") from None


def _yaml_runtime():
    """Lazy, exact version/platform gate; no parser fallback or bootstrap."""
    if not (sys.implementation.name=="cpython" and sys.version_info[:2]==(3,12)
            and sys.platform=="linux" and platform.machine()=="x86_64"):
        raise PlannerError("pnpm metadata requires CPython 3.12 on Linux x86_64")
    try:
        version=importlib.metadata.version("PyYAML")
    except importlib.metadata.PackageNotFoundError:
        raise PlannerError("pnpm metadata requires optional pinned PyYAML 6.0.5") from None
    if version!="6.0.5":
        raise PlannerError("pnpm metadata requires optional pinned PyYAML 6.0.5")
    expected=_installed_yaml_path()
    _verify_yaml_import_origin(expected)
    try:
        yaml=importlib.import_module("yaml")
        if (yaml.__version__!="6.0.5" or yaml.__with_libyaml__ is not True
                or not hasattr(yaml,"CBaseLoader") or yaml._yaml.get_version()!=(0,2,6)):
            raise PlannerError("pnpm metadata requires libyaml 0.2.6 CBaseLoader")
    except (ImportError,AttributeError,OSError):
        raise PlannerError("pnpm metadata requires libyaml 0.2.6 CBaseLoader") from None
    _verify_yaml_import_origin(expected)
    return yaml


class PlannerError(ValueError):pass
def require(ok,msg):
    if not ok:raise PlannerError(msg)
def canonical(v):
    try:return (json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    except (ValueError,TypeError,RecursionError):raise PlannerError("noncanonical value") from None
class _BlockerAccumulator:
    """Bound materialized diagnostics before final canonical plan emission."""
    __slots__=("rows","bytes")
    def __init__(self):
        self.rows=[];self.bytes=0
    def add(self,code,path,detail):
        require(type(code) is str and 0<len(code)<=256 and type(path) is str and 0<len(path)<=768
            and type(detail) is str and len(detail)<=25_000,"blocker detail budget")
        row={"code":code,"path":path,"detail":detail}
        # Count each attempt, even duplicates, before retaining another row.
        size=len(canonical(row))
        require(len(self.rows)<MAX_EDGES and self.bytes+size<=MAX_BLOCKER_BYTES,
                "metadata blocker materialization byte budget")
        self.rows.append(row);self.bytes+=size

def _bounded_plan_bytes(v):
    """Emit canonical immutable JSON without allocating an unbounded output."""
    out=bytearray()
    enc=json.JSONEncoder(ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
    for part in enc.iterencode(v):
        b=part.encode("ascii")
        require(len(out)+len(b)+1<=MAX_PLAN_BYTES,"metadata plan byte budget")
        out.extend(b)
    out.extend(b"\n")
    return bytes(out)
def digest(b):return hashlib.sha256(b).hexdigest()
def git_blob(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
def pairs(rows):
    d=dict(rows);require(len(d)==len(rows),"duplicate JSON key");return d
def bad_constant(_):raise PlannerError("nonfinite JSON value")
def decode(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_INPUT,"input byte budget")
    try:
        # Exact byte pins are checked before parsing; never interpret scripts.
        return json.loads(raw,object_pairs_hook=pairs,parse_constant=bad_constant)
    except (ValueError,UnicodeError,RecursionError) as e:
        if isinstance(e,PlannerError):raise
        raise PlannerError("malformed JSON") from None
def sealed(raw,pin):
    require(type(pin) is str and HEX64.fullmatch(pin) and type(raw) is bytes and 0<len(raw)<=MAX_INPUT and digest(raw)==pin,"unreviewed metadata bytes")
    v=decode(raw);require(canonical(v)==raw,"noncanonical sealed data");return v
def safe_path(v):
    return type(v) is str and 0<len(v)<=768 and all(p not in ("",".","..") and PATH_PART.fullmatch(p) for p in v.split("/"))
def lock_path(v):return v=="." or safe_path(v)
def valid_name(v):return type(v) is str and len(v)<=214 and NAME.fullmatch(v) is not None
def mapping(v,label):
    require(type(v) is dict and all(type(k) is str for k in v),f"invalid {label} mapping")
    return v
def stringmap(v,label):
    v=mapping(v,label)
    require(all(type(s) is str and len(s)<=10_000 for s in v.values()),f"invalid {label} string values")
    return v

# CBaseLoader preserves scalar strings. libyaml event preflight bounds and
# rejects aliases/tags before construction; each map rejects duplicate keys.
def _parse_yaml(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_INPUT,"YAML input size")
    yaml=_yaml_runtime()
    class UniqueBaseLoader(yaml.CBaseLoader):
        def construct_mapping(self,node,deep=False):
            rows={}
            for k,v in node.value:
                key=self.construct_object(k,deep=deep)
                require(type(key) is str and key not in rows,"duplicate/non-string YAML key")
                rows[key]=self.construct_object(v,deep=deep)
            return rows
    try:
        depth=0;events=0;docs=0
        for e in yaml.parse(raw,Loader=yaml.CBaseLoader):
            events+=1;require(events<=2_000_000,"YAML event budget")
            require(not getattr(e,"anchor",None) and not getattr(e,"tag",None) and not isinstance(e,yaml.events.AliasEvent),"YAML alias/anchor/tag refusal")
            if isinstance(e,(yaml.events.SequenceStartEvent,yaml.events.MappingStartEvent)):
                depth+=1;require(depth<=64,"YAML depth budget")
            elif isinstance(e,(yaml.events.SequenceEndEvent,yaml.events.MappingEndEvent)):depth-=1
            elif isinstance(e,yaml.events.DocumentStartEvent):
                docs+=1;require(docs<=2,"too many YAML documents")
        out=list(yaml.load_all(raw,Loader=UniqueBaseLoader))
        require(out and len(out)<=2 and all(type(v) is dict for v in out),"invalid YAML document")
        return out
    except yaml.YAMLError:raise PlannerError("malformed YAML") from None

def _glob_pattern(pattern):
    """Bounded literal/segment wildcard/globstar grammar, no shell expansion."""
    require(type(pattern) is str and 0<len(pattern)<=768,"invalid workspace glob")
    exclude=pattern.startswith("!");p=pattern[1:] if exclude else pattern
    if p.startswith("./"):p=p[2:]
    require(p and not p.startswith("/") and not p.endswith("/") and "\\" not in p and
        all(part not in ("",".","..","node_modules") and re.fullmatch(r"[A-Za-z0-9_.@+*?-]+",part) and
            ("**" not in part or part=="**") for part in p.split("/")),"unsupported workspace glob")
    # fnmatch.translate uses bounded non-backtracking atomic groups in supported
    # Python; never form one unbounded multi-segment regular expression.
    parts=tuple(None if part=="**" else (part.startswith("."),re.compile(fnmatch.translate(part))) for part in p.split("/"))
    require(len(parts)<=64,"workspace glob segment budget")
    return exclude,parts
def glob_match(path,parts):
    segments=path.split("/")
    # Common workspace patterns do not need DP.
    if all(p is not None for p in parts):
        return len(parts)==len(segments) and all((allowdot or not s.startswith(".")) and r.fullmatch(s)
            for s,(allowdot,r) in zip(segments,parts))
    n=len(segments);prev=[True]+[False]*n
    for part in parts:
        row=[False]*(n+1)
        if part is None:
            row[0]=prev[0]
            for i,segment in enumerate(segments,1):
                row[i]=prev[i] or (row[i-1] and not segment.startswith("."))
        else:
            allowdot,r=part
            for i,segment in enumerate(segments,1):
                row[i]=prev[i-1] and (allowdot or not segment.startswith(".")) and bool(r.fullmatch(segment))
        prev=row
    return prev[n]
def _selected(path,patterns):
    if path==".":return True
    if "node_modules" in path.split("/"):return False
    return any(not excl and glob_match(path,r) for excl,r in patterns) and not any(excl and glob_match(path,r) for excl,r in patterns)
def relative(origin,ref):
    require(type(ref) is str and 0<len(ref)<=768 and not ref.startswith("/") and "\\" not in ref and ":" not in ref,"unsupported local reference")
    p=posixpath.normpath(posixpath.join(origin,ref))
    require(lock_path(p) and p!=".." and not p.startswith("../"),"local reference escapes tree")
    return p

def package_dir(path):
    require(path=="package.json" or path.endswith("/package.json"),"invalid package manifest path")
    return "." if path=="package.json" else path[:-13]
def capture(raw,pin,files):
    x=sealed(raw,pin)
    required={"schema","repo","commit","tree","files","capture_scope","excluded_prefixes","configuration_paths","license"}
    require(type(x) is dict and set(x)==required and x["schema"]=="pnpm-reviewed-metadata-input-v1"
        and x["capture_scope"]=="reviewed-manifest-path-inventory","unsupported metadata capture")
    require(type(x["repo"]) is str and
        re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",x["repo"]) and
        all(type(x[k]) is str and HEX40.fullmatch(x[k]) for k in ("commit","tree")),"invalid source provenance")
    require(type(x["license"]) is str and 0<len(x["license"])<=2048,"missing license provenance")
    require(type(files) is dict and 0<len(files)<=MAX_FILES and
        all(type(b) is bytes for b in files.values()) and sum(map(len,files.values()))<=MAX_INPUT,"invalid/over-budget input bytes")
    for field in ("excluded_prefixes","configuration_paths"):
        require(type(x[field]) is list and all(safe_path(p) for p in x[field]) and x[field]==sorted(set(x[field])),"invalid provenance paths")
    rows=mapping({},"files");seen_case=set()
    require(type(x["files"]) is list and len(x["files"])==len(files),"capture inventory count mismatch")
    for row in x["files"]:
        require(type(row) is dict and set(row)=={"path","git_sha1","size"} and safe_path(row["path"])
            and row["path"] not in rows and row["path"].casefold() not in seen_case
            and type(row["git_sha1"]) is str and HEX40.fullmatch(row["git_sha1"]) and
            type(row["size"]) is int and row["size"]>=0,"invalid captured metadata row")
        p=row["path"];seen_case.add(p.casefold())
        require(p in files and len(files[p])==row["size"] and git_blob(files[p])==row["git_sha1"],"captured blob identity mismatch")
        require(p in ("pnpm-workspace.yaml","pnpm-lock.yaml") or p=="package.json" or p.endswith("/package.json"),"unexpected non-metadata input")
        require(not any(p==q or p.startswith(q+"/") for q in x["excluded_prefixes"]),"capture includes excluded prefix")
        rows[p]=row
    require(list(rows)==sorted(rows) and set(rows)==set(files) and {"package.json","pnpm-workspace.yaml","pnpm-lock.yaml"}<=set(rows),"metadata inventory disagreement")
    return x

def target_declaration(spec,name,origin,by_name,by_path):
    p=spec.removeprefix("workspace:")
    if p.startswith((".", "/")):
        d=relative(origin,p);return (d if d in by_path else None,"path")
    alias=p.rsplit("@",1)
    if len(alias)==2 and valid_name(alias[0]):
        name,p=alias
    target=by_name.get(name)
    if not target:return None,"missing"
    actual=by_path[target].get("version")
    if p in ("*","^","~"):return target,"workspace"
    if VERSION.fullmatch(p) and p==actual:return target,"workspace"
    return None,"version-review"

def _exact_snapshot_ref(name,raw,snapshots):
    candidates=sorted({p for p in (name+"@"+raw,raw) if p in snapshots})
    return candidates[0] if len(candidates)==1 else None


def _snapshot_base(key,packages):
    candidates=[key] if key in packages else [key[:i] for i,c in enumerate(key) if c=="(" and key[:i] in packages]
    return candidates[0] if len(candidates)==1 else None


def _host_constraints(row):
    fields={f:row[f] for f in ("cpu","os","libc","engines","hasBin") if f in row}
    for k in ("cpu","os","libc"):
        if k in fields:require(type(fields[k]) is list and all(type(v) is str for v in fields[k]),"invalid platform constraint")
    if "engines" in fields:stringmap(fields["engines"],"engine constraints")
    if "hasBin" in fields:require(fields["hasBin"] in ("true","false"),"invalid hasBin metadata")
    return fields


def snapshot_index(doc,label,block):
    pkgs=mapping(doc.get("packages",{}),label+" packages")
    snaps=mapping(doc.get("snapshots",{}),label+" snapshots")
    require(len(pkgs)<=MAX_FILES and len(snaps)<=MAX_FILES and all(0<len(k)<=10_000 for k in pkgs),"lock package/snapshot budget")
    require(sum(len(k)*(k.count("(")+1) for k in snaps)<=20_000_000,"snapshot key lookup work budget")
    base={}
    for s,row in snaps.items():
        require(0<len(s)<=10_000,"snapshot key budget")
        mapping(row,label+" snapshot")
        candidate=_snapshot_base(s,pkgs)
        if candidate is None:block("snapshot-base-unresolved",label,s)
        else:base[s]=candidate
    def lookup(name,raw):return _exact_snapshot_ref(name,raw,snaps)
    edges=[]
    for s,row in sorted(snaps.items()):
        for f in ("dependencies","optionalDependencies"):
            for name,ref in sorted(stringmap(row.get(f,{}),label+" snapshot references").items()):
                target=lookup(name,ref)
                if target is None:block("missing-snapshot-edge",label,s+" :: "+name+" :: "+ref)
                edges.append({"from":s,"name":name,"section":f,"reference":ref,"to":target})
                require(len(edges)<=MAX_EDGES,"snapshot edge budget")
        # Peer contexts are preserved by exact snapshot keys, not solved.
    facts=[]
    for k,row in sorted(pkgs.items()):
        mapping(row,label+" package facts")
        # The hash binds *all* facts including unknown keys. No download.
        facts.append({"key":k,"sha256":digest(canonical(row)),"resolution_kind":
            "integrity" if type(row.get("resolution")) is dict and "integrity" in row["resolution"] else "other",
            "host_constraints":_host_constraints(row)})
    return {"package_keys":facts,"snapshots":[{"key":s,"base":base.get(s),"sha256":digest(canonical(r))} for s,r in sorted(snaps.items())],
        "edges":edges},lookup,base

def ordered_value(v,depth=0):
    require(depth<=64,"export tree depth budget")
    if type(v) is dict:return ["object",[[k,ordered_value(x,depth+1)] for k,x in v.items()]]
    if type(v) is list:return ["array",[ordered_value(x,depth+1) for x in v]]
    return ["scalar",v]

def export_rows(project,raw,block):
    """Preserve exact conditional export trees; no source-path existence claim."""
    out=[]
    for f in ("exports","imports","main","module","types","typings","bin","browser","react-native"):
        if f not in raw:continue
        v=raw[f]
        entries=v if type(v) is dict and (f in ("imports","bin","browser") or all(k.startswith(".") for k in v)) else {".":v}
        for name,val in sorted(entries.items()):
            # exact canonical subtree, not flattened sorted condition order.
            data=ordered_value(val)
            out.append({"field":f,"name":name,"value_sha256":digest(canonical(data)),"ordered_value":data})
            if f=="imports" or "*" in name:block("dynamic-export-review",project,f+":"+name)
    return out

def lock_docs(files,w,root,block):
    docs=_parse_yaml(files["pnpm-lock.yaml"])
    require(all(d.get("lockfileVersion")=="9.0" for d in docs),"unsupported lockfile version")
    boot=docs[0] if len(docs)==2 else None;project=docs[-1]
    require("importers" in project and "configDependencies" not in project and "packageManagerDependencies" not in project,"not a project lock document")
    if boot is not None:
        require(set(boot)<= {"lockfileVersion","importers","packages","snapshots"},"unsupported boot lock fields")
        b=mapping(boot.get("importers"),"boot importers")
        require(set(b)=={"."},"not a boot lock document")
        row=mapping(b["."],"boot importer")
        require(set(row)<= {"configDependencies","packageManagerDependencies"} and bool(row),"not a boot lock document")
        mgr=mapping(row.get("packageManagerDependencies",{}),"boot package manager references").get("pnpm")
        if mgr is not None:
            require(type(mgr) is dict and set(mgr)=={"specifier","version"} and all(type(v) is str for v in mgr.values()),"invalid package-manager pin")
            if root.get("packageManager")!="pnpm@"+mgr["specifier"] or mgr["version"]!=mgr["specifier"]:
                block("boot-package-manager-mismatch",".","packageManager vs boot lock")
        block("boot-authority-not-reviewed",".","boot lock metadata, no executable install")
    if project.get("pnpmfileChecksum") or w.get("configDependencies"):
        block("configuration-hook-review",".","configuration resolution code not captured")
    unknown=set(project)-{"lockfileVersion","settings","catalogs","overrides","packageExtensionsChecksum","pnpmfileChecksum","patchedDependencies","ignoredOptionalDependencies","importers","packages","snapshots","time","neverBuiltDependencies","onlyBuiltDependencies"}
    for k in sorted(unknown):block("unknown-lock-field",".",k)
    return boot,project

def _build(capture_bytes,expected_capture_sha,files):
    meta=capture(capture_bytes,expected_capture_sha,files)
    collector=_BlockerAccumulator()
    blockers=collector.rows
    block=collector.add
    block("source-discovery-not-verified",".","metadata only; no source bodies, resource, effects or source tests reviewed")
    block("external-implementation-not-reviewed",".","lock metadata does not establish equivalent Blood implementation")
    for p in meta["configuration_paths"]:block("configuration-hook-review",".",p)
    workspace=_parse_yaml(files["pnpm-workspace.yaml"]);require(len(workspace)==1,"workspace needs one YAML document")
    w=mapping(workspace[0],"workspace")
    patterns=w.get("packages",[])
    require(type(patterns) is list and len(patterns)<=256,"workspace glob budget")
    parsed=tuple(_glob_pattern(p) for p in patterns)
    mode="shared-lockfile"
    if w.get("sharedWorkspaceLockfile","true")!="true":
        mode="separate-lockfiles-unreviewed"
        block("separate-lockfiles-review",".","sharedWorkspaceLockfile differs")
    for f in sorted(set(w)-{"packages","catalog","catalogs","sharedWorkspaceLockfile"}):block("workspace-configuration-review",".",f)
    for k,v in sorted(stringmap(w.get("patchedDependencies",{}),"workspace patches").items()):
        block("patch-input-not-reviewed",".",k+" :: "+str(v))
    manifests={}
    for path,b in sorted(files.items()):
        if path=="package.json" or path.endswith("/package.json"):
            d=decode(b);require(type(d) is dict,"package manifest object required");manifests[package_dir(path)]=d
    require(sum(len(p.split("/")) for p in manifests)*sum(len(parts) for _,parts in parsed)<=20_000_000,"workspace matching work budget")
    included={p:m for p,m in manifests.items() if _selected(p,parsed)}
    by_name={}
    for p,m in included.items():
        name=m.get("name")
        require(valid_name(name) and name not in by_name,"missing or duplicate workspace package name")
        require(m.get("version") is None or (type(m["version"]) is str and len(m["version"])<=1024),"invalid workspace package version")
        by_name[name]=p
    boot,lock=lock_docs(files,w,manifests["."],block)
    importers=mapping(lock["importers"],"lock importers")
    require(all(lock_path(p) for p in importers),"invalid lock importer paths")
    expected=set(included);seen=set(importers)
    for p in sorted(expected-seen):block("lock-importer-missing",p,"workspace importer missing")
    for p in sorted(seen-expected):block("lock-importer-extra",p,"not matched workspace importer")
    lock_graph,lookup,base_by_snapshot=snapshot_index(lock,"project-lock",block)
    boot_graph,boot_lookup,_=snapshot_index(boot,"boot-lock",block) if boot else ({"package_keys":[],"snapshots":[],"edges":[]},None,{})
    boot_entries=[]
    if boot:
        for sec,table in sorted(boot["importers"]["."].items()):
            for name,row in sorted(mapping(table,"boot references").items()):
                require(type(row) is dict and set(row)=={"specifier","version"} and all(type(v) is str for v in row.values()),"invalid boot reference")
                target=boot_lookup(name,row["version"])
                if target is None:block("missing-boot-snapshot",".",sec+" :: "+name)
                boot_entries.append({"section":sec,"name":name,**row,"to":target})
    boot_graph["entrypoints"]=boot_entries
    declarations=[];projects=[];workspace_edges=set()
    catalog=mapping(w.get("catalog",{}),"default catalog")
    catalogs=mapping(w.get("catalogs",{}),"named catalogs")
    lock_catalogs=mapping(lock.get("catalogs",{}),"lock catalogs")
    overrides=stringmap(w.get("overrides",{}),"workspace overrides")
    lock_overrides=stringmap(lock.get("overrides",{}),"lock overrides")
    selector_by_name=defaultdict(list)
    for selector,configured in sorted(overrides.items()):
        alias=selector.rsplit("@",1)
        if len(alias)==2 and valid_name(alias[0]):
            name=alias[0];cv=None
            if configured.startswith("catalog:"):
                cat=configured[8:] or "default"
                cv=(catalog if cat=="default" else mapping(catalogs.get(cat,{}),"named catalog")).get(name)
            selector_by_name[name].append({"selector":selector,"configured":configured,"lock":lock_overrides.get(selector),"configured_catalog_value":cv})
    def catalog_value(spec,name,path):
        cat=spec[8:] or "default"
        tab=catalog if cat=="default" else mapping(catalogs.get(cat,{}),"named catalog")
        effective=tab.get(name)
        lrow=mapping(lock_catalogs.get(cat,{}),"lock catalog").get(name)
        # pnpm can resolve a direct catalog override and omit its entry from
        # lock catalogs; the lock overrides map then supplies exact evidence.
        direct=overrides.get(name)
        via_override=(type(effective) is str and
                      ((direct==spec and lock_overrides.get(name)==effective)
                       or (type(direct) is str and not direct.startswith("catalog:") and lock_overrides.get(name)==direct)))
        row_valid=(type(lrow) is dict and set(lrow)=={"specifier","version"} and all(type(v) is str for v in lrow.values()) and lrow["specifier"]==effective)
        if type(effective) is not str or (not via_override and not row_valid):
            block("unresolved-catalog",path,name+" :: "+spec);return spec,None
        return effective,lrow["version"] if row_valid and not via_override else None
    for p,m in sorted(included.items()):
        importer=mapping(importers.get(p,{}),"importer")
        for sec in sorted(set(importer)-set(LINK_SECTIONS)-{"dependenciesMeta","publishDirectory","peerDependencies","optionalDependencies"}):
            block("unknown-importer-field",p,sec)
        exports=export_rows(p,m,block)
        scripts=stringmap(m.get("scripts",{}),"scripts")
        for s in sorted(scripts):block("script-host-review",p,s)
        for f in ("engines","os","cpu","libc","gypfile","binary","dependenciesMeta","peerDependenciesMeta","bundledDependencies","bundleDependencies","packageManager","pnpm","workspaces"):
            if f in m:block("host-or-resolution-review",p,f)
        declared=set()
        for sec in DECLARATION_SECTIONS:
            for name,spec in sorted(stringmap(m.get(sec,{}),sec).items()):
                require(valid_name(name),"invalid dependency name")
                require(len(declarations)<MAX_EDGES,"declaration budget")
                declared.add((sec,name))
                effective=spec;catalog_pin=None;review_needed=False
                row=mapping(importer.get(sec,{}),sec).get(name)
                # catalog specifiers are expanded in pnpm importer entries.
                if spec.startswith("catalog:"):
                    effective,catalog_pin=catalog_value(spec,name,p)
                    review_needed=effective.startswith("catalog:")
                override=None
                if name in overrides:
                    declared_override=overrides[name]
                    ov,_=catalog_value(declared_override,name,p) if declared_override.startswith("catalog:") else (declared_override,None)
                    if lock_overrides.get(name)==ov and not ov.startswith("catalog:"):
                        override={"declared":declared_override,"effective":ov,"lock":lock_overrides[name]}
                        effective=ov;catalog_pin=None
                    else:
                        review_needed=True;block("direct-override-mismatch",p,name+" :: "+declared_override)
                if row is None:
                    block("unresolved-peer" if sec=="peerDependencies" else "lock-declaration-missing",p,sec+" :: "+name)
                    declarations.append({"from":p,"section":sec,"name":name,"specifier":spec,"effective":effective,"kind":"unresolved","to":None,"lock_ref":None,"override":override,"selector_override_candidates":selector_by_name[name]})
                    continue
                require(type(row) is dict and set(row)=={"specifier","version"} and all(type(v) is str for v in row.values()),"invalid importer dependency row")
                lock_version=row["version"];to=None;key=None;observed_key=None;kind="unresolved"
                if row["specifier"]!=effective and not (override is None and row["specifier"]==spec):
                    review_needed=True
                    block("lock-specifier-review",p,name+" :: "+spec+" :: "+row["specifier"])
                if effective.startswith("workspace:"):
                    try:
                        declared_target,reason=target_declaration(effective,name,p,by_name,included)
                        actual=relative(p,lock_version[5:]) if lock_version.startswith("link:") else None
                    except PlannerError:declared_target=None;reason="unsafe-path";actual=None
                    if declared_target is None or actual!=declared_target:
                        block("workspace-link-mismatch",p,name+" :: "+effective+" :: "+lock_version+" :: "+reason)
                    elif review_needed:
                        block("workspace-link-specifier-review",p,name)
                        workspace_edges.add((p,actual));kind="workspace-link-review"
                    else:to=actual;kind="workspace-link";workspace_edges.add((p,to))
                elif lock_version.startswith("link:"):
                    block("implicit-or-unreviewed-link",p,name+" :: "+lock_version)
                elif effective.startswith(("file:","link:")) or lock_version.startswith("file:"):
                    kind="file-dependency";key=lookup(name,lock_version);observed_key=key
                    block("file-dependency",p,name+" :: "+effective+" :: "+lock_version)
                    if effective.startswith("file:"):
                        try:
                            target=relative(p,effective[5:])
                            # Only link the tracked manifest if exact local lock path.
                            lock_base=lock_version[5:].split("(",1)[0] if lock_version.startswith("file:") else ""
                            if target in manifests and target==lock_base:
                                to=target
                                if target in included:workspace_edges.add((p,target))
                            elif target in manifests:block("file-target-mismatch",p,name+" :: "+target)
                        except PlannerError:block("file-reference-escape",p,name)
                else:
                    key=lookup(name,lock_version);observed_key=key
                    if key is None:block("missing-external-snapshot",p,name+" :: "+lock_version)
                    else:
                        # The observed lock key is not enough: importer alias
                        # identity (and exact literal versions) must match its
                        # underlying package facts. General semver is deferred.
                        package=name;wanted=effective
                        if effective.startswith("npm:"):
                            alias=effective[4:].rsplit("@",1)
                            if len(alias)==2 and valid_name(alias[0]):
                                package,wanted=alias
                            else:
                                block("unsupported-npm-alias",p,name+" :: "+effective);key=None
                        base=base_by_snapshot.get(observed_key,"")
                        if key is not None and (not base.startswith(package+"@") or
                            (VERSION.fullmatch(wanted) and base!=package+"@"+wanted)):
                            block("external-package-identity-mismatch",p,name+" :: "+effective+" :: "+base);key=None
                        if key is not None and catalog_pin is not None and base!=package+"@"+catalog_pin:
                            block("catalog-resolution-mismatch",p,name+" :: "+catalog_pin+" :: "+base);key=None
                        if key is not None:kind="external-snapshot"
                    if effective.startswith(("git+","git:","http:","https:","github:","jsr:","npm:")) and not effective.startswith("npm:"):
                        review_needed=True;block("non-registry-dependency-review",p,name+" :: "+effective)
                    elif ":" in effective and not effective.startswith(("npm:","catalog:")):
                        review_needed=True;block("unknown-dependency-protocol",p,name+" :: "+effective)
                    if key is not None and review_needed:kind="external-observed-review";key=None
                if key is not None and "patch_hash=" in key:block("patched-dependency-review",p,name+" :: "+key)
                declarations.append({"from":p,"section":sec,"name":name,"specifier":spec,"effective":effective,
                    "kind":kind,"to":to,"lock_ref":key,"observed_lock_ref":observed_key,"lock_version":lock_version,"lock_specifier":row["specifier"],
                    "override":override,"catalog_resolution_pin":catalog_pin,"selector_override_candidates":selector_by_name[name]})
                require(len(declarations)<=MAX_EDGES,"declaration budget")
        # pnpm can auto-install peers and apply overrides; extra rows are retained
        # as unresolved evidence rather than silently treated as manifest edges.
        for sec in LINK_SECTIONS:
            for n,r in sorted(mapping(importer.get(sec,{}),sec).items()):
                if (sec,n) not in declared:
                    block("lock-only-dependency-review",p,sec+" :: "+n)
        path="package.json" if p=="." else p+"/package.json"
        projects.append({"path":p,"name":m["name"],"version":m.get("version"),"manifest_sha256":digest(files[path]),
            "importer_sha256":digest(canonical(importer)),"exports":exports,"scripts_sha256":digest(canonical(scripts))})
    blocked=sorted({(x["code"],x["path"],x["detail"]) for x in blockers})
    blockers=[dict(zip(("code","path","detail"),r)) for r in blocked]
    counts=Counter(r["kind"] for r in declarations)
    stats={"workspace_packages":len(projects),"nonworkspace_manifests":len(manifests)-len(projects),
        "lock_importers":len(importers),"lock_packages":len(lock_graph["package_keys"]),"lock_snapshots":len(lock_graph["snapshots"]),
        "boot_packages":len(boot_graph["package_keys"]),"boot_snapshots":len(boot_graph["snapshots"]),
        "external_snapshot_edges":len(lock_graph["edges"]),"boot_snapshot_edges":len(boot_graph["edges"]),
        "workspace_links":counts["workspace-link"],"workspace_file_links":sum(r["kind"]=="file-dependency" and r["to"] in included for r in declarations),
        "tracked_file_manifest_links":sum(r["kind"]=="file-dependency" and r["to"] in manifests for r in declarations),
        "direct_override_declarations":sum(r["override"] is not None for r in declarations),
        "declarations":len(declarations),"runtime_declarations":sum(r["section"]!="devDependencies" for r in declarations),
        "external_declarations":counts["external-snapshot"],
        "external_observed_review_declarations":counts["external-observed-review"],
        "external_observed_snapshot_refs":sum(r["kind"] in ("external-snapshot","external-observed-review") and r.get("observed_lock_ref") is not None for r in declarations),
        "file_declarations":counts["file-dependency"],"unresolved_declarations":counts["unresolved"]+counts["external-observed-review"]+counts["workspace-link-review"],
        "workspace_edges_unique":len(workspace_edges),"export_entries":sum(len(r["exports"]) for r in projects),
        "export_subpath_entries":sum(e["field"]=="exports" for r in projects for e in r["exports"]),
        "other_entrypoint_entries":sum(e["field"]!="exports" for r in projects for e in r["exports"]),
        "blockers":len(blockers),
        "override_keys":len(mapping(lock.get("overrides",{}),"overrides")),"patched_dependency_keys":len(mapping(lock.get("patchedDependencies",{}),"patches")),
        "project_host_constraints":{f:sum(f in r["host_constraints"] for r in lock_graph["package_keys"]) for f in ("cpu","os","libc","engines","hasBin")},
        "boot_host_constraints":{f:sum(f in r["host_constraints"] for r in boot_graph["package_keys"]) for f in ("cpu","os","libc","engines","hasBin")}}
    return {"schema":PROFILE,"capture_sha256":expected_capture_sha,"source":{"repo":meta["repo"],"commit":meta["commit"],"tree":meta["tree"],"license":meta["license"]},
        "capture_scope":meta["capture_scope"],"excluded_prefixes":meta["excluded_prefixes"],"configuration_paths":meta["configuration_paths"],
        "workspace_mode":mode,"metadata_importer_set_matches":expected==seen,"dependency_completeness_verified":False,"whole_project_complete":False,
        "source_executed":False,"target_executed":False,"workspace_sha256":digest(files["pnpm-workspace.yaml"]),"lock_sha256":digest(files["pnpm-lock.yaml"]),
        "projects":projects,"nonworkspace_manifests":[{"path":p,"sha256":digest(files[p+"/package.json"])} for p in sorted(set(manifests)-set(included))],
        "declarations":declarations,"workspace_edges":[list(r) for r in sorted(workspace_edges)],"external_graph":lock_graph,"boot_graph":boot_graph,
        "override_records":[{"selector":k,"configured":overrides.get(k),"lock":lock_overrides.get(k)} for k in sorted(set(overrides)|set(lock_overrides))],
        "blockers":blockers,"stats":stats}

def _impacted(old,new):
    """Conservative metadata invalidation, never evidence reuse.

    Only a known manifest-local change on an otherwise unchanged graph can
    take the reverse-dependency fast path. Unexplained changes invalidate all
    rather than granting an empty impact hint.
    """
    if old==new:return ()
    a={r["path"]:r for r in old["projects"]};b={r["path"]:r for r in new["projects"]}
    all_paths=tuple(sorted(set(a)|set(b)))
    local_fields={"capture_sha256","projects","declarations","blockers"}
    if set(a)!=set(b) or any(old[k]!=new[k] for k in set(old)-local_fields):
        return all_paths
    if old["capture_sha256"]==new["capture_sha256"]:
        # Different output cannot be attributed to an unchanged exact capture.
        return all_paths
    seen={p for p in a if a[p]!=b[p]}
    if not seen or any(a[p]["manifest_sha256"]==b[p]["manifest_sha256"] or
                           a[p]["importer_sha256"]!=b[p]["importer_sha256"] for p in seen):
        return all_paths
    # Other local evidence must be explained by changes to those same rows.
    for field,key in (("declarations","from"),("blockers","path")):
        prior=tuple(r for r in old[field] if r[key] not in seen)
        current=tuple(r for r in new[field] if r[key] not in seen)
        if prior!=current:return all_paths
    rev=defaultdict(set)
    for src,dst in old["workspace_edges"]:rev[dst].add(src)
    todo=list(seen)
    while todo:
        for d in rev[todo.pop()]:
            if d not in seen:seen.add(d);todo.append(d)
    return tuple(sorted(seen))

def plan_metadata(capture_bytes: bytes, expected_capture_sha256: str, files: dict[str,bytes]) -> bytes:
    """Return canonical immutable diagnostic bytes for reviewed path/blob metadata.

    The caller supplies and independently pins the path inventory. The inventory
    establishes exact captured metadata, not source-tree completeness. This API
    cannot authorize source execution, package installation, migration, or a
    complete dependency proof. No source body or package contents are accepted.
    """
    try:
        return _bounded_plan_bytes(_build(capture_bytes,expected_capture_sha256,files))
    except PlannerError:
        raise
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        raise PlannerError("malformed pnpm metadata structure") from None


def _hash64(v):return type(v) is str and HEX64.fullmatch(v) is not None


def _path_list(v):
    return type(v) is list and all(safe_path(p) for p in v) and v==sorted(set(v))


def _validate_recorded_graph(graph,boot=False):
    fields={"package_keys","snapshots","edges"}|({"entrypoints"} if boot else set())
    require(type(graph) is dict and set(graph)==fields and all(type(v) is list and len(v)<=MAX_EDGES for v in graph.values()),
            "invalid recorded lock graph")
    packages={};snapshots={}
    for row in graph["package_keys"]:
        require(type(row) is dict and set(row)=={"key","sha256","resolution_kind","host_constraints"}
                and type(row["key"]) is str and 0<len(row["key"])<=10_000 and row["key"] not in packages and _hash64(row["sha256"])
                and row["resolution_kind"] in ("integrity","other") and type(row["host_constraints"]) is dict,
                "invalid recorded lock package")
        require(_host_constraints(row["host_constraints"])==row["host_constraints"],"invalid recorded host metadata")
        packages[row["key"]]=row
    for row in graph["snapshots"]:
        require(type(row) is dict and set(row)=={"key","base","sha256"} and type(row["key"]) is str and 0<len(row["key"])<=10_000
                and row["key"] not in snapshots and _hash64(row["sha256"]) and (row["base"] is None or type(row["base"]) is str),
                "invalid recorded lock snapshot")
        snapshots[row["key"]]=row
    require(len(packages)<=MAX_FILES and len(snapshots)<=MAX_FILES and list(packages)==sorted(packages)
            and list(snapshots)==sorted(snapshots) and sum(len(k)*(k.count("(")+1) for k in snapshots)<=20_000_000,
            "noncanonical recorded lock graph")
    for key,row in snapshots.items():
        require(row["base"]==_snapshot_base(key,packages),"inconsistent recorded lock base")
    seen=set()
    for row in graph["edges"]:
        require(type(row) is dict and set(row)=={"from","name","section","reference","to"}
                and type(row["from"]) is str and row["from"] in snapshots and type(row["name"]) is str
                and row["section"] in ("dependencies","optionalDependencies") and type(row["reference"]) is str,
                "invalid recorded lock edge")
        token=(row["from"],row["section"],row["name"])
        require(token not in seen and row["to"]==_exact_snapshot_ref(row["name"],row["reference"],snapshots),
                "inconsistent recorded lock edge")
        seen.add(token)
    if boot:
        seen=set()
        for row in graph["entrypoints"]:
            require(type(row) is dict and set(row)=={"section","name","specifier","version","to"}
                    and row["section"] in ("configDependencies","packageManagerDependencies")
                    and all(type(row[k]) is str for k in ("name","specifier","version")),"invalid recorded boot reference")
            token=(row["section"],row["name"])
            require(token not in seen and row["to"]==_exact_snapshot_ref(row["name"],row["version"],snapshots),
                    "inconsistent recorded boot reference")
            seen.add(token)
    return snapshots


def _sealed_plan(raw,expected_sha256):
    p=sealed(raw,expected_sha256)
    fields={"schema","capture_sha256","source","capture_scope","excluded_prefixes","configuration_paths",
        "workspace_mode","metadata_importer_set_matches","dependency_completeness_verified","whole_project_complete",
        "source_executed","target_executed","workspace_sha256","lock_sha256","projects","nonworkspace_manifests",
        "declarations","workspace_edges","external_graph","boot_graph","override_records","blockers","stats"}
    require(type(p) is dict and set(p)==fields and p["schema"]==PROFILE and all(p[k] is False for k in
            ("dependency_completeness_verified","whole_project_complete","source_executed","target_executed")),
            "metadata plan cannot assert executable or source completeness")
    require(all(_hash64(p[k]) for k in ("capture_sha256","workspace_sha256","lock_sha256")),"invalid metadata file identity")
    source=p["source"]
    require(type(source) is dict and set(source)=={"repo","commit","tree","license"} and
            type(source["repo"]) is str and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",source["repo"]) and
            all(type(source[k]) is str and HEX40.fullmatch(source[k]) for k in ("commit","tree")) and
            type(source["license"]) is str and 0<len(source["license"])<=2048,"invalid metadata source identity")
    require(p["capture_scope"]=="reviewed-manifest-path-inventory" and type(p["metadata_importer_set_matches"]) is bool
            and p["workspace_mode"] in ("shared-lockfile","separate-lockfiles-unreviewed")
            and _path_list(p["configuration_paths"]) and _path_list(p["excluded_prefixes"]),"invalid metadata capture policy")
    rows=p["projects"];edges=p["workspace_edges"]
    require(type(rows) is list and 0<len(rows)<=MAX_FILES and
        all(type(r) is dict and set(r)=={"path","name","version","manifest_sha256","importer_sha256","scripts_sha256","exports"}
            and lock_path(r["path"]) and valid_name(r["name"]) and (r["version"] is None or type(r["version"]) is str)
            and all(_hash64(r[k]) for k in ("manifest_sha256","importer_sha256","scripts_sha256"))
            and type(r["exports"]) is list for r in rows),"invalid metadata project rows")
    names=[r["path"] for r in rows]
    require("." in names and names==sorted(set(names)) and len({n.casefold() for n in names})==len(names),
            "missing root or noncanonical metadata project paths")
    require(len({r["name"] for r in rows})==len(rows),"duplicate metadata workspace names")
    projects={r["path"]:r for r in rows};by_name={r["name"]:r["path"] for r in rows}
    for row in rows:
        for e in row["exports"]:
            require(type(e) is dict and set(e)=={"field","name","value_sha256","ordered_value"} and
                type(e["field"]) is str and type(e["name"]) is str and _hash64(e["value_sha256"])
                and digest(canonical(e["ordered_value"]))==e["value_sha256"],"invalid export descriptor identity")
    nested=p["nonworkspace_manifests"]
    require(type(nested) is list and len(nested)+len(rows)<=MAX_FILES and
        all(type(r) is dict and set(r)=={"path","sha256"} and safe_path(r["path"]) and _hash64(r["sha256"]) for r in nested),
        "invalid unreviewed metadata manifest")
    local=[r["path"] for r in nested]
    require(local==sorted(set(local)) and len({k.casefold() for k in names+local})==len(names)+len(local),
            "overlapping or duplicate metadata manifest")
    names=set(names);all_paths=names|set(local)
    require(type(edges) is list and len(edges)<=MAX_EDGES and
        all(type(e) is list and len(e)==2 and all(type(k) is str and k in names for k in e) for e in edges),
        "invalid metadata dependency edges")
    require(edges==[list(e) for e in sorted(set(tuple(e) for e in edges))],"noncanonical metadata dependency edges")
    external_snapshots=_validate_recorded_graph(p["external_graph"])
    _validate_recorded_graph(p["boot_graph"],True)
    declared=p["declarations"];derived=set();seen=set()
    require(type(declared) is list and len(declared)<=MAX_EDGES,"invalid metadata declaration inventory")
    for d in declared:
        require(type(d) is dict and type(d.get("from")) is str and d["from"] in names and valid_name(d.get("name"))
            and d.get("section") in DECLARATION_SECTIONS and type(d.get("specifier")) is str and type(d.get("effective")) is str
            and d.get("kind") in ("workspace-link","workspace-link-review","file-dependency","external-snapshot","external-observed-review","unresolved"),
            "invalid metadata declaration")
        src,name,kind,to=d["from"],d["name"],d["kind"],d.get("to")
        token=(src,d["section"],name)
        require(token not in seen,"duplicate metadata declaration");seen.add(token)
        if kind in ("workspace-link","workspace-link-review"):
            ref=d.get("lock_version")
            require(type(ref) is str and ref.startswith("link:") and d["effective"].startswith("workspace:"),
                    "invalid metadata workspace reference")
            target=relative(src,ref[5:])
            declared_target,_=target_declaration(d["effective"],name,src,by_name,projects)
            require(target in names and declared_target==target and (to==target if kind=="workspace-link" else to is None),
                    "inconsistent metadata workspace reference")
            derived.add((src,target))
        elif kind=="file-dependency" and to is not None:
            ref=d.get("lock_version")
            require(type(to) is str and to in all_paths and d["effective"].startswith("file:") and type(ref) is str and ref.startswith("file:")
                    and relative(src,d["effective"][5:])==to==ref[5:].split("(",1)[0],"inconsistent metadata file reference")
            if to in names:derived.add((src,to))
        else:
            require(to is None,"unexpected metadata declaration target")
        admitted,observed=d.get("lock_ref"),d.get("observed_lock_ref")
        for ref in (admitted,observed):
            require(ref is None or (type(ref) is str and ref in external_snapshots),"unknown declaration snapshot")
        if kind in ("external-snapshot","external-observed-review"):
            ref=d.get("lock_version")
            require(type(ref) is str and observed is not None and observed==_exact_snapshot_ref(name,ref,external_snapshots)
                and (admitted==observed if kind=="external-snapshot" else admitted is None),"inconsistent metadata snapshot declaration")
    require(derived=={tuple(e) for e in edges},"inconsistent metadata dependency edges")
    stats=p["stats"]
    require(type(stats) is dict and all(type(stats.get(k)) is int and stats[k]==v for k,v in
            (("workspace_packages",len(rows)),("workspace_edges_unique",len(edges)),("declarations",len(declared)),
             ("nonworkspace_manifests",len(nested)),("lock_packages",len(p["external_graph"]["package_keys"])),
             ("lock_snapshots",len(external_snapshots)),("external_snapshot_edges",len(p["external_graph"]["edges"])),
             ("boot_packages",len(p["boot_graph"]["package_keys"])),("boot_snapshots",len(p["boot_graph"]["snapshots"])),
             ("boot_snapshot_edges",len(p["boot_graph"]["edges"])))),"metadata graph counts disagree")
    for k,v in stats.items():
        if k in ("project_host_constraints","boot_host_constraints"):
            require(type(v) is dict and set(v)=={"cpu","os","libc","engines","hasBin"} and all(type(n) is int and n>=0 for n in v.values()),"invalid metadata host counts")
        else:require(type(v) is int and v>=0,"invalid metadata count")
    override_records=p["override_records"]
    require(type(override_records) is list and len(override_records)<=MAX_EDGES and
        all(type(r) is dict and set(r)=={"selector","configured","lock"} and type(r["selector"]) is str
            and all(r[k] is None or type(r[k]) is str for k in ("configured","lock")) and (r["configured"] is not None or r["lock"] is not None)
            for r in override_records),"invalid metadata override rows")
    selectors=[r["selector"] for r in override_records]
    require(selectors==sorted(set(selectors)),"noncanonical metadata override rows")
    require(type(p["blockers"]) is list and len(p["blockers"])<=MAX_EDGES and
            all(type(r) is dict and set(r)=={"code","path","detail"} and all(type(v) is str for v in r.values()) for r in p["blockers"]),
            "invalid metadata blocker rows")
    return p


def impacted_metadata(old_plan_bytes: bytes, old_plan_sha256: str,
                      new_plan_bytes: bytes, new_plan_sha256: str) -> tuple[str,...]:
    """Conservative metadata planning impact only. Never reuse execution evidence."""
    try:
        old=_sealed_plan(old_plan_bytes,old_plan_sha256);new=_sealed_plan(new_plan_bytes,new_plan_sha256)
        return _impacted(old,new)
    except PlannerError:
        raise
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        raise PlannerError("malformed metadata impact input") from None
