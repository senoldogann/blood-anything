"""Static relational source-state admission, separate from the typed wire.

The predicate interpreter is generic over integer fields. Guard specifications are
trusted, source-reviewed profile data (not automatically translated method bodies).
"""
import hashlib
import json
from dataclasses import replace
from types import MappingProxyType
from typing import NamedTuple
from codec import Codec, SourceError, TransportRefusal, dump, fail
from lq_profile import M, bounds

class PredictedSourceError(SourceError):
    """The reviewed constructor predicate would fail, not an observed raised exception."""
    observed=False
    def __init__(self,source_type,constructor,reason):
        super().__init__(f"{source_type} predicted in {constructor}: {reason}")
        self.source_type=source_type
        self.constructor=constructor
        self.reason=reason

class Clause(NamedTuple):
    # Every pair is an integer less-than-or-equal relation; str operands name fields.
    le: tuple[tuple[str | int,str | int],...]
    reason: str

class Guard(NamedTuple):
    class_sha256: str
    method_sha256: str
    source_type: str
    clauses: tuple[Clause,...]

# Source-reviewed specification, pinned to complete class and method bytes.
# The static gate reports the violated predicate, not an actual runtime message/trace.
def landq_guards():
    return {
        M+"WindowPolicy":Guard(
            "170557b4e6dad20cbfc5c908c57f33bd4e8d94874c699fd1974e82ee6e300a94",
            "f8d4eb0a14ec35176643f955b3f2c3a192dfffb74bc15fcf253d522e023fa730",
            M+"PolicyError",(Clause(((1,"minimum"),("minimum","maximum")),"1 <= minimum <= maximum"),
                             Clause(((0,"grow"),),"grow >= 0"))),
        M+"SettlePolicy":Guard(
            "fff9cece4657d06f43f45ee6e644f6e6a2d950026255aedf39cdf53418ff4449",
            "f234bb987d093d743fd6b3e5348649e02bd68167d87447a02ae930375fd14c6f",
            M+"PolicyError",(Clause(((0,"max_infra_retries"),),"max_infra_retries >= 0"),)),
    }

def records(root):
    """Find every reachable compiled record, including nested union alternatives."""
    seen=set(); result={}; work=[root]
    while work:
        t=work.pop()
        if id(t) in seen: continue
        seen.add(id(t))
        _,_,k,p=t
        if k=="record":
            name,fields=p
            if name in result and result[name]!=fields: fail("conflicting nominal record definitions")
            result[name]=fields
            work.extend(c for _,c in fields)
        elif k in ("tuple","list","sequence","frozenset"): work.append(p)
        elif k in ("tuple-fixed","mapping"): work.extend(p)
        elif k=="union": work.extend(p.values())
    return result

def hex_sha256(s):
    return type(s) is str and len(s)==64 and all(ch in "0123456789abcdef" for ch in s)

def compile_guards(defs,schema,guards):
    by_type={}; chosen={}; widen=set()
    if type(guards) is not dict: fail("invalid source guard configuration")
    for name,fields in records(schema.root).items():
        if name not in schema.ready or schema.ready[name][2]!="record" or schema.ready[name][3]!=(name,fields):
            fail("source-state admission requires a compiled named reference")
        if name not in defs: fail("source-state admission requires named declared records")
        declaration=defs[name]
        if declaration.get("kind")!="record" or declaration.get("name")!=name: fail("wrong record declaration")
        declared_fields=declaration.get("fields")
        if type(declared_fields) is not list or tuple(x["name"] for x in declared_fields)!=tuple(n for n,_ in fields):
            fail("record field layout does not match declaration")
        methods=declaration.get("deferred_methods")
        if methods==[] and name not in guards: continue
        if methods!=["__post_init__"]: fail("unsupported deferred record behavior")
        if name not in guards: fail("constructor body has no reviewed source guard")
        g=guards[name]
        if type(g) is not Guard or not hex_sha256(g.class_sha256) or not hex_sha256(g.method_sha256) or type(g.source_type) is not str:
            fail("invalid constructor guard")
        if declaration.get("span",{}).get("sha256")!=g.class_sha256: fail("stale constructor guard")
        index={n:i+2 for i,(n,t) in enumerate(fields) if t[2]=="int"}
        test=[]
        if type(g.clauses) is not tuple or not 1<=len(g.clauses)<=16: fail("invalid guard clauses")
        for clause in g.clauses:
            if type(clause) is not Clause or type(clause.reason) is not str or type(clause.le) is not tuple or not 1<=len(clause.le)<=16:
                fail("invalid guard clause")
            cmp=[]
            def operand(x):
                if type(x) is int and -2**31<=x<2**31: return (False,x)
                if type(x) is str and x in index:
                    widen.add((name,x)); return (True,index[x])
                fail("guard operand is not a declared integer field or i32 constant")
            for pair in clause.le:
                if type(pair) is not tuple or len(pair)!=2: fail("invalid guard comparison")
                cmp.append((operand(pair[0]),operand(pair[1])))
            test.append((tuple(cmp),clause.reason))
        by_type[name]=(g.source_type,tuple(test)); chosen[name]=g
    return MappingProxyType(by_type),MappingProxyType(chosen),frozenset(widen)

class SourceAdmission:
    """Bounded static validation over pretyped values, no source imports or execution."""
    def __init__(self,defs,root,guards,*,root_rule=None,field_bounds=None,limits=None):
        self.codec=Codec(defs,root,bounds=field_bounds,root_rule=root_rule,limits=limits)
        self.rules,self.guards,widen=compile_guards(defs,self.codec.schema,guards)
        self.admission_id=hashlib.sha256(dump(["source-admission-v1",self.codec.domain_id,sorted(self.guards.items())])).hexdigest()
        # Normal valid values only use the strict codec. A second codec widens lower
        # bounds solely to classify invalid integer constructor arguments if all
        # other wire conditions hold. It never grants admission.
        adjusted=None
        for key in widen:
            r=(field_bounds or {}).get(key)
            if r is not None and r.integer is not None and r.integer[0]>-2**31:
                if adjusted is None: adjusted=dict(field_bounds)
                adjusted[key]=replace(r,integer=(-2**31,r.integer[1]))
        self.diagnostic_codec=None if adjusted is None else Codec(defs,root,bounds=adjusted,root_rule=root_rule,limits=limits)

    def _check(self,typed):
        """Inspect canonical values only; not a public validator for raw objects."""
        if not self.rules: return
        work=[typed]
        while work:
            node=work.pop()
            if type(node) is not list: continue
            tag=node[0]
            if tag=="r":
                if node[1] in self.rules:
                    err,checks=self.rules[node[1]]
                    def value(op): return node[op[1]] if op[0] else op[1]
                    for comparisons,reason in checks:
                        if not all(value(left)<=value(right) for left,right in comparisons):
                            raise PredictedSourceError(err,node[1],reason)
                work.extend(reversed(node[2:]))
            elif tag=="e": continue
            elif tag=="m":
                for k,v in reversed(node[1:]): work.extend((v,k))
            else: work.extend(reversed(node[1:]))

    @staticmethod
    def _checked_payload(codec,raw):
        # Only used immediately on bytes emitted by that trusted codec.
        return json.loads(raw[len(codec.head):-2])

    def admit(self,value):
        try: strict=self.codec.encode(value)
        except TransportRefusal as original:
            if self.diagnostic_codec is None: raise
            try: raw=self.diagnostic_codec.encode(value)
            except TransportRefusal: raise original from None
            self._check(self._checked_payload(self.diagnostic_codec,raw))
            raise original
        typed=self._checked_payload(self.codec,strict)
        self._check(typed)
        return typed

def admission_for(defs,root,root_rule=None):
    """Landq's source-reviewed guards and local typed profile."""
    return SourceAdmission(defs,root,landq_guards(),root_rule=root_rule,field_bounds=bounds())
