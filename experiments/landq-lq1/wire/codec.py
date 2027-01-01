"""Experimental, inert typed data frames. Not an interpreter or constructor executor."""
from dataclasses import dataclass
from typing import NamedTuple
from types import MappingProxyType
import hashlib
import json

class TransportRefusal(ValueError):
    """The input, type description or output frame is outside this wire contract."""

class SourceError(Exception):
    """Base class for source diagnostics, separate from transport refusal; Codec never raises it."""

@dataclass(frozen=True)
class FrameLimits:
    bytes: int = 4096
    cells: int = 256
    depth: int = 32
    items: int = 32
    text: int = 128

@dataclass(frozen=True)
class Rule:
    count: tuple[int,int] | None = None
    integer: tuple[int,int] | None = None
    inner: 'Rule | None' = None
    text: int | None = None
    content_bytes: int | None = None
    positions: tuple['Rule', ...] | None = None

class _Limits(NamedTuple):
    bytes: int
    cells: int
    depth: int
    items: int
    text: int

class _Rule(NamedTuple):
    count: tuple[int,int] | None = None
    integer: tuple[int,int] | None = None
    inner: '_Rule | None' = None
    text: int | None = None
    content_bytes: int | None = None
    positions: tuple['_Rule', ...] | None = None

UNIT = Rule()
_DEFAULT = _Rule()
def fail(reason): raise TransportRefusal(reason)
def dump(v): return json.dumps(v,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode("ascii")
def sig(v):
    cls=type(v)
    if cls is int: return ("int",)
    if cls is bool: return ("bool",)
    if cls is str: return ("str",)
    if v is None: return ("none",)
    if cls is not list or not v or type(v[0]) is not str: fail("expected typed value")
    if v[0] in ("r","e"):
        if len(v)<2 or type(v[1]) is not str: fail("missing nominal type")
        return (v[0],v[1])
    return (v[0],)

class Schema:
    """Compile and fingerprint only the reachable, non-recursive and unambiguous layout."""
    def __init__(self,defs,root):
        self.ready={}; self.active=set()
        self.shapes={}; self.defs=defs
        self.depth=0; self.fuel=4096
        self.root=self.build(root)
        self.id=hashlib.sha256(dump([self.root[0],sorted(self.shapes.items())])).hexdigest().encode()

    def build(self,d):
        self.depth+=1; self.fuel-=1
        if self.depth>32 or self.fuel<0: fail("schema exceeds local budget")
        try: return self._build(d)
        except (KeyError,IndexError,TypeError,RecursionError): fail("invalid schema")
        finally: self.depth-=1

    def _build(self,d):
        k=d["kind"]
        if k=="ref":
            n=d["name"]
            if n in self.active: fail("recursive declaration")
            if n not in self.ready:
                if n not in self.defs: fail("unknown reference")
                self.active.add(n)
                inner=self.build(self.defs[n])
                self.active.remove(n)
                self.shapes[n]=inner[0]
                self.ready[n]=(("ref",n),inner[1],inner[2],inner[3])
            return self.ready[n]
        if k=="alias": return self.build(d["target"])
        if k in ("int","str","bool","none"): return ((k,),((k,),),k,None)
        if k in ("tuple","list","frozenset","sequence"):
            child=self.build(d["item"])
            if k=="frozenset" and not hashable(child): fail("not an admitted homogeneous hashable set element")
            tags={"tuple":("t",),"list":("l",),"frozenset":("s",),"sequence":("t","l")}[k]
            return ((k,child[0]),tuple((tag,) for tag in tags),k,child)
        if k in ("union","tuple-fixed"):
            items=tuple(self.build(t) for t in d["items"])
            if k=="union":
                by={}
                for item in items:
                    for s in item[1]:
                        if s in by: fail("ambiguous union")
                        by[s]=item
                if not by: fail("empty union")
                return ((k,tuple(i[0] for i in items)),tuple(by),k,by)
            return ((k,tuple(i[0] for i in items)),(("t",),),k,items)
        if k=="mapping":
            key=self.build(d["key"]); value=self.build(d["value"])
            if key[2] not in ("str","int","bool","enum"): fail("mapping needs one scalar key type")
            return ((k,key[0],value[0]),(("m",),),k,(key,value))
        if k=="record":
            n=d["name"]; fs=tuple((f["name"],self.build(f["type"])) for f in d["fields"])
            if len(set(f[0] for f in fs))!=len(fs): fail("duplicate field")
            return ((k,n,tuple((f,t[0]) for f,t in fs)),(("r",n),),k,(n,fs))
        if k=="enum":
            n=d["name"]; es={e["name"]:e["value"]["value"] for e in d["members"]}
            if len(es)!=len(d["members"]) or len(set(es.values()))!=len(es): fail("enum aliases not admitted")
            return ((k,n,tuple(es.items())),(("e",n),),k,(n,frozenset(es)))
        fail("unsupported schema kind: "+k)

def hashable(t):
    _,_,kind,p=t
    if kind in ("int","bool","str","none","enum","frozenset"): return True
    if kind=="record": return all(hashable(v) for _,v in p[1])
    if kind=="tuple": return hashable(p)
    if kind=="tuple-fixed": return all(hashable(v) for v in p)
    # No union equality mixing (e.g. True == 1) or containers with mutable values.
    return False

def freeze_rule(r,fuel,depth=0):
    fuel[0]-=1
    if type(r) is not Rule or depth>32 or fuel[0]<0: fail("invalid or oversized rule")
    for x in (r.text,r.content_bytes):
        if x is not None and (type(x) is not int or x<0): fail("invalid limit")
    for x in (r.count,r.integer):
        if x is not None and (type(x) is not tuple or len(x)!=2 or not all(type(a) is int for a in x) or x[0]>x[1]): fail("invalid range")
    if r.count is not None and r.count[0]<0: fail("negative cardinality")
    inner=freeze_rule(r.inner,fuel,depth+1) if r.inner is not None else None
    positions=None
    if r.positions is not None:
        if type(r.positions) is not tuple or len(r.positions)>32 or r.inner is not None: fail("invalid positional policy")
        positions=tuple(freeze_rule(item,fuel,depth+1) for item in r.positions)
    return _Rule(r.count,r.integer,inner,r.text,r.content_bytes,positions)

def freeze_limits(value):
    if type(value) is not FrameLimits: fail("invalid limits")
    snapshot=_Limits(value.bytes,value.cells,value.depth,value.items,value.text)
    if not all(type(x) is int for x in snapshot): fail("invalid limits")
    if not (1<=snapshot.bytes<=4096 and 1<=snapshot.cells<=256 and 1<=snapshot.depth<=32
            and 0<=snapshot.items<=32 and 0<=snapshot.text<=128): fail("invalid local limits")
    return snapshot

class Codec:
    def __init__(self,defs,root,*,limits=None,bounds=None,root_rule=None):
        self.limits=freeze_limits(FrameLimits() if limits is None else limits)
        self.schema=Schema(defs,root)
        if bounds is not None and type(bounds) is not dict: fail("invalid bounds")
        if bounds is not None and len(bounds)>2048: fail("bounds exceed local budget")
        frozen={}; fuel=[4096]
        self.root_rule=_DEFAULT if root_rule is None else freeze_rule(root_rule,fuel)
        for key,r in (bounds or {}).items():
            if type(key) is not tuple or len(key)!=2 or any(type(x) is not str for x in key): fail("invalid bound path")
            frozen[key]=freeze_rule(r,fuel)
        self.bounds=MappingProxyType(frozen)
        self.domain_id=hashlib.sha256(dump([self.schema.id.decode(), self.limits, self.root_rule,
                sorted(self.bounds.items())])).hexdigest()
        self.head=b'["LQ1","'+self.schema.id+b'",'

    def encode(self,v):
        b=Builder(self)
        out=bytearray()
        b.put(out,self.head)
        b.node(out,self.schema.root,v,self.root_rule,1)
        b.put(out,b']\n')
        return bytes(out)

    def decode(self,raw):
        if type(raw) is not bytes or len(raw)>self.limits.bytes: fail("frame bytes")
        if not raw.startswith(self.head) or not raw.endswith(b']\n'): fail("frame type or version")
        blob=raw[len(self.head):-2]
        try: v=json.loads(blob)
        except (ValueError,TypeError,UnicodeError,RecursionError): fail("invalid JSON value")
        if self.encode(v)!=raw: fail("noncanonical encoding")
        return v

    def equal(self,a,b):
        return self.encode(a)==self.encode(b)

class Builder:
    def __init__(self,c): self.c=c; self.left=c.limits.bytes; self.cells=c.limits.cells
    def put(self,out,raw):
        self.left-=len(raw)
        if self.left<0: fail("frame exceeds bytes limit")
        out.extend(raw)
    def node(self,out,t,v,r,depth):
        self.cells-=1
        if self.cells<0: fail("frame exceeds cells limit")
        if depth>self.c.limits.depth: fail("frame depth")
        s=sig(v)
        if s not in t[1]: fail("wrong type or unknown variant")
        _,_,k,p=t
        while k=="union": _,_,k,p=p[s]
        if k=="int":
            lo,hi=r.integer or (-2**31,2**31-1)
            if not max(lo,-2**31)<=v<=min(hi,2**31-1): fail("integer bound")
        if k=="str":
            cap=self.c.limits.text
            if len(v)>min(r.text if r.text is not None else cap,cap) or not all(' '<=ch<='~' for ch in v): fail("text domain")
        if k in ("int","bool","str","none"): self.put(out,dump(v)); return
        if k=="enum":
            if len(v)!=3 or type(v[2]) is not str or v[2] not in p[1]: fail("unknown enum member")
            self.put(out,dump(v)); return
        if k=="record":
            name,fs=p
            if len(v)!=2+len(fs): fail("record arity")
            self.put(out,b'["r",'+dump(name))
            for (f,child),x in zip(fs,v[2:]):
                self.put(out,b','); self.node(out,child,x,self.c.bounds.get((name,f),_DEFAULT),depth+1)
            self.put(out,b']'); return
        n=len(v)-1
        low,high=r.count or (0,self.c.limits.items)
        if not low<=n<=min(high,self.c.limits.items): fail("collection cardinality")
        if k=="tuple-fixed" and len(p)!=n: fail("tuple arity")
        if r.positions is not None and (k!="tuple-fixed" or len(r.positions)!=n): fail("positional policy arity")
        self.put(out,b'['+dump(v[0]))
        inner=r.inner or _DEFAULT
        payload=0
        if k in ("frozenset","mapping"):
            parts={}
            for x in v[1:]:
                scratch=bytearray()
                if k=="mapping":
                    if type(x) is not list or len(x)!=2: fail("expected map pair")
                    self.put(scratch,b'['); self.node(scratch,p[0],x[0],_DEFAULT,depth+1)
                    key=bytes(scratch[1:]); self.put(scratch,b',')
                    self.node(scratch,p[1],x[1],inner,depth+1); self.put(scratch,b']')
                else:
                    self.node(scratch,p,x,inner,depth+1); key=bytes(scratch)
                if key in parts: fail("duplicate key or set member")
                parts[key]=scratch; payload+=len(scratch)
            for key in sorted(parts): self.put(out,b','); out.extend(parts[key])
        else:
            for i,x in enumerate(v[1:]):
                child=p[i] if k=="tuple-fixed" else p
                self.put(out,b','); start=len(out)
                self.node(out,child,x,r.positions[i] if r.positions is not None else inner,depth+1); payload+=len(out)-start
        if r.content_bytes is not None and payload>r.content_bytes: fail("aggregate child bytes")
        self.put(out,b']')
