"""Static typed-IR Blood renderer. It renders audited data; it executes no source."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

Obj = dict[str, Any]
ID = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,63}")
PIN = "c3b7430d145ebedb7248e0b92a86780d14c8c211"
LIMIT = 2**63 - 1
PRIMITIVES = {"int": "i64", "bool": "bool", "str": "str"}


class RenderError(ValueError):
    """IR or target representation outside the current static profile."""


def need(ok: bool, why: str) -> None:
    if not ok:
        raise RenderError(why)


def canonical(obj: object) -> bytes:
    return (json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("ascii")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def ident(name: object) -> str:
    need(type(name) is str and ID.fullmatch(name) is not None, "invalid IR identifier")
    return name


def qualified(name: object) -> str:
    need(type(name) is str and len(name) <= 255 and "." in name, "invalid qualified name")
    for item in name.split("."):
        ident(item)
    return name


def function_name(qid: str) -> str:
    qid = qualified(qid)
    return "py_" + qid.rsplit(".", 1)[-1] + "_" + sha(qid.encode("ascii"))[:12]


def argument_name(s: str) -> str:
    return "p_" + ident(s)


def option_payload(typ: Obj) -> Obj | None:
    if typ.get("kind") == "union":
        items = typ["items"]
        if len(items) == 2 and {"kind": "none"} in items:
            return next(t for t in items if t != {"kind": "none"})
    return None


def native_type(typ: Obj, abi: Obj, depth: int = 0) -> str:
    need(isinstance(typ, dict) and depth <= 24, "invalid native type descriptor")
    kind = typ.get("kind")
    if kind in PRIMITIVES:
        return PRIMITIVES[kind]
    if kind == "ref":
        name = qualified(typ["name"])
        sym = abi["symbols"].get(name)
        need(sym is not None, "unresolved nominal type " + name)
        return "migrant.layout." + ident(sym["target"])
    if kind in {"tuple", "list", "sequence", "frozenset", "set"}:
        wrapper = "Set" if kind in {"frozenset","set"} else "Vec"
        if wrapper == "Set":
            need(typ["item"].get("kind") in PRIMITIVES, "unverified set element equality/hash")
        return "std." + wrapper + "<" + native_type(typ["item"], abi, depth+1) + ">"
    if kind == "mapping":
        need(typ["key"].get("kind") in PRIMITIVES, "unverified map key equality/hash")
        return "std.Map<" + native_type(typ["key"], abi, depth+1)+", "+native_type(typ["value"], abi, depth+1)+">"
    if kind == "tuple-fixed":
        items = typ["items"]
        need(isinstance(items, list) and 2 <= len(items) <= 32, "unsupported fixed tuple width")
        return "(" + ", ".join(native_type(t, abi, depth+1) for t in items) + ")"
    payload = option_payload(typ)
    if payload is not None:
        return "std.Option<" + native_type(payload, abi, depth+1) + ">"
    raise RenderError("unsupported target type: " + repr(kind))


def interval(node: Obj) -> tuple[int, int]:
    value = node.get("interval")
    need(isinstance(value, list) and len(value) == 2 and all(type(x) is int for x in value)
         and -LIMIT-1 <= value[0] <= value[1] <= LIMIT, "missing or unsafe integer interval")
    return value[0],value[1]


def line_span(span: object, lines: list[bytes]) -> tuple[tuple[int,int],tuple[int,int]]:
    need(isinstance(span,list) and len(span)==4 and all(type(x) is int for x in span),"invalid source span")
    a,b,c,d=span
    need(1<=a<=c<=len(lines) and 0<=b<=len(lines[a-1]) and 0<=d<=len(lines[c-1]) and (a,b)<(c,d),
         "source span outside captured bytes")
    return (a,b),(c,d)


def scalar_copy(typ: Obj, abi: Obj) -> bool:
    return typ["kind"] in {"int","bool"} or (typ["kind"]=="ref" and
               abi["symbols"].get(typ["name"],{}).get("kind")=="enum")


class Renderer:
    def __init__(self, abi: Obj, definitions: Obj, function_table: Obj,
                 qid: str, func: Obj, raw_source_bytes: bytes):
        self.abi=abi
        self.definitions=definitions
        self.functions=function_table
        self.qid=qualified(qid)
        self.func=func
        self.result=func["return"]
        self.lines=raw_source_bytes.splitlines()
        need(func.get("source_sha256")==sha(raw_source_bytes),"IR function does not match captured raw source")
        self.start,self.end=line_span(func["span"],self.lines)
        self.params={}
        for p in func["parameters"]:
            n=ident(p["name"])
            need(n not in self.params, "duplicate parameter name")
            t=p["type"]
            native_type(t,self.abi)
            if t["kind"]=="int":
                interval(p)
            self.params[n]=p
        self._counter=0
        self._expression_depth=0

    def temporary(self) -> str:
        self._counter+=1
        return "tmp_"+str(self._counter)

    def verify_span(self,node: Obj) -> None:
        a,b=line_span(node["span"],self.lines)
        need(self.start<=a<b<=self.end,"IR node references a different source declaration")

    def expression(self,node: Obj,env:dict[str,dict]) -> str:
        self.verify_span(node)
        self._expression_depth+=1
        need(self._expression_depth<=64,"expression nesting limit")
        try:
            return self.expr_impl(node,env)
        finally:
            self._expression_depth-=1

    def env_type(self, env:dict[str,dict], name:str)->Obj:
        binding=env.get(name)
        need(binding is not None,"unresolved local " + name)
        return binding

    def type_of(self,node: Obj)->Obj:
        return node["type"]

    def integer_interval(self,node:Obj)->tuple[int,int]:
        need(node["type"]=={"kind":"int"},"integer expression type mismatch")
        return interval(node)

    def bool_expr(self,node:Obj,env:dict[str,dict])->str:
        need(node["type"]=={"kind":"bool"},"nonboolean condition")
        return self.expression(node,env)

    def record_args(self,node:Obj,env:dict[str,dict])->list[str]:
        name=qualified(node["name"])
        need(node["type"]=={"kind":"ref","name":name}, "record expression identity mismatch")
        sym=self.abi["symbols"].get(name)
        need(sym is not None and sym["kind"]=="record","unknown record")
        d=self.definitions[name]
        fields=d["fields"]
        need(node["field_count"]==len(fields),"record arity mismatch")
        items=node["assignments"]
        need(isinstance(items,list) and len(items)==len(fields),"missing record assignments")
        indices=[a["index"] for a in items]
        need(all(type(i) is int for i in indices) and sorted(indices)==list(range(len(fields))),"invalid field coverage")
        # No reordering an expression which could observe different state.
        # This specific profile evaluates pure atom/field/literal nodes only
        # when source keyword order differs from dataclass order.
        if indices!=list(range(len(fields))):
            need(all(a["value"]["op"] in {"arg","literal","field"} for a in items),"record evaluation order not admitted")
        values={}
        for a in items:
            i=a["index"]
            values[i]=self.coerce(a["value"],fields[i]["type"],env)
        return [ident(sym["fields"][i]["target"])+": "+values[i] for i in range(len(fields))]

    def expr_impl(self,node:Obj,env:dict[str,dict])->str:
        op=node["op"]; t=node["type"]
        if op=="literal":
            v=node["value"]
            if t=={"kind":"bool"}:
                need(type(v) is bool,"bool literal mismatch")
                return str(v).lower()
            if t=={"kind":"int"}:
                need(type(v) is int and interval(node)==(v,v),"number literal mismatch")
                return str(v)
            raise RenderError("unsupported literal")
        if op=="arg":
            n=ident(node["name"])
            need(self.env_type(env,n)==t,"argument/local type mismatch")
            if t["kind"]=="int":
                lohi=interval(node)
                if n in self.params and "interval" in self.params[n]:
                    base=interval(self.params[n])
                    need(lohi==base,"integer argument range not equal to admitted signature")
            return argument_name(n)
        if op=="field":
            q=qualified(node["record"])
            v=node["value"]
            need(v["type"]=={"kind":"ref","name":q},"record read type mismatch")
            sym=self.abi["symbols"].get(q)
            i=node["index"]
            need(sym is not None and sym["kind"]=="record" and type(i) is int and 0<=i<len(sym["fields"]),"unknown field index")
            need(t==self.definitions[q]["fields"][i]["type"],"record field type mismatch")
            if t["kind"]=="int":
                interval(node)
            return "("+self.expression(v,env)+")."+ident(sym["fields"][i]["target"])
        if op in {"not","and","or"}:
            need(t=={"kind":"bool"},"boolean result expected")
            if op=="not":
                return "!("+self.bool_expr(node["value"],env)+")"
            v=node["values"]
            need(isinstance(v,list) and 2<=len(v)<=64,"boolean vector arity")
            join=" && " if op=="and" else " || "
            return "("+join.join(self.bool_expr(x,env) for x in v)+")"
        if op=="equal":
            l,r=node["left"],node["right"]
            need(t=={"kind":"bool"} and l["type"]==r["type"] and scalar_copy(l["type"],self.abi),"unverified scalar equality")
            return "("+self.expression(l,env)+" == "+self.expression(r,env)+")"
        if op in {"add","floor-divide"}:
            l,r=node["left"],node["right"]
            a,b=self.integer_interval(l); c,d=self.integer_interval(r)
            if op=="add":
                want=(a+c,b+d); sign="+"
            else:
                need(a>=0 and c>0,"signed floor division or zero divisor not admitted")
                want=(a//d,b//c); sign="/"
            inferred=self.integer_interval(node)
            need(inferred==want,"integer operation interval not independently established")
            return "("+self.expression(l,env)+" "+sign+" "+self.expression(r,env)+")"
        if op in {"min","max"}:
            xs=node["values"]
            need(len(xs)==2,"only binary min/max")
            l,r=xs
            a,b=self.integer_interval(l); c,d=self.integer_interval(r)
            fn=min if op=="min" else max
            need(self.integer_interval(node)==(fn(a,c),fn(b,d)),"invalid min/max interval")
            # IR here contains only proven-total arithmetic over tracked i64
            # intervals. Re-reading a pure branch cannot have side effects.
            left,right=self.expression(l,env),self.expression(r,env)
            need(all(x["op"] in {"arg","field","literal","add","floor-divide","min","max"} for x in xs),
                 "non-total min/max operands")
            cmp="<=" if op=="min" else ">="
            return "if "+left+" "+cmp+" "+right+" { "+left+" } else { "+right+" }"
        if op=="record":
            name=node["name"]
            fields=self.record_args(node,env)
            return native_type({"kind":"ref","name":name},self.abi)+" { "+", ".join(fields)+" }"
        raise RenderError("unsupported expression op: "+str(op))

    def owned(self,node:Obj,env:dict[str,dict])->str:
        text=self.expression(node,env)
        if node["op"] in {"arg","field"} and not scalar_copy(node["type"],self.abi):
            return "("+text+").clone()"
        return text

    def coerce(self,node:Obj,expected:Obj,env:dict[str,dict])->str:
        t=node["type"]
        if t==expected:
            return self.owned(node,env)
        payload=option_payload(expected)
        if payload is not None:
            if t=={"kind":"none"} and node.get("op")=="literal" and node.get("value") is None:
                self.verify_span(node)
                return "std.Option.None"
            need(t==payload,"invalid option payload")
            return "std.Option.Some("+self.owned(node,env)+")"
        need(expected.get("kind")=="ref" and t.get("kind")=="ref","unsupported type conversion")
        sym=self.abi["symbols"].get(expected["name"])
        need(sym is not None and sym["kind"]=="alias","return is not a nominal tagged union")
        variants=[v for v in sym["variants"] if v["source"]==t["name"]]
        need(len(variants)==1,"no unique variant injection")
        v=variants[0]
        expr=self.owned(node,env) # validate even when unit data discarded
        case=native_type(expected,self.abi)+"."+ident(v["target"])
        if v["payload_field"] is None:
            need(node["op"] in {"record","arg"},"nontrivial zero-field payload")
            return case
        return case+"("+expr+")"

    def statements(self,body:list[Obj],env:dict[str,dict],indent:int=1)->list[str]:
        need(1<=indent<=64 and isinstance(body,list),"invalid statement block")
        out=[]; pad="    "*indent
        for s in body:
            self.verify_span(s)
            op=s["op"]
            if op=="return":
                v=s["value"]
                if self.result["kind"]=="int":
                    actual=interval(v)
                    lo,hi=self.func["return_interval"]
                    need(type(lo) is int and type(hi) is int and lo<=actual[0]<=actual[1]<=hi,"return interval outside declared result")
                # A Blood return of an if expression must wrap that expr.
                expr=self.coerce(v,self.result,env)
                out.append(pad+"return "+expr)
            elif op=="if":
                out.append(pad+"if "+self.bool_expr(s["condition"],env)+" {")
                out+=self.statements(s["then"],dict(env),indent+1)
                if s["otherwise"]:
                    out.append(pad+"} else {")
                    out+=self.statements(s["otherwise"],dict(env),indent+1)
                out.append(pad+"}")
            elif op=="match":
                v=s["subject"]; t=v["type"]
                need(v["op"]=="arg" and t["kind"]=="ref","match requires nominal borrowed subject")
                sym=self.abi["symbols"].get(t["name"])
                need(sym is not None and sym["kind"]=="alias","unknown match subject")
                source_tags={a["source"]:a["target"] for a in sym["variants"]}
                seen=set(); cases=s["cases"]
                need(isinstance(cases,list) and cases and cases[-1]["tags"] is None,"match must end in wildcard")
                subject=self.expression(v,env)
                for i,c in enumerate(cases):
                    self.verify_span(c)
                    tags=c["tags"]
                    if tags is None:
                        need(i==len(cases)-1,"nonfinal wildcard")
                        out.append(pad+("} else {" if i else "{"))
                    else:
                        need(isinstance(tags,list) and tags and len(set(tags))==len(tags) and
                             all(tag in source_tags and tag not in seen for tag in tags),"unknown/repeated match tags")
                        seen.update(tags)
                        tests=" || ".join("("+subject+" is ."+ident(source_tags[tag])+")" for tag in tags)
                        out.append(pad+("} else if " if i else "if ")+tests+" {")
                    out+=self.statements(c["body"],dict(env),indent+1)
                out.append(pad+"}")
            else:
                raise RenderError("unsupported statement: "+str(op))
        return out

    def guarantees_return(self,body:list[Obj])->bool:
        for s in body:
            if s["op"]=="return":
                return True
            if s["op"]=="if" and self.guarantees_return(s["then"]) and self.guarantees_return(s["otherwise"]):
                return True
            if s["op"]=="match" and s["cases"] and s["cases"][-1]["tags"] is None and all(self.guarantees_return(c["body"]) for c in s["cases"]):
                return True
        return False

    def render(self)->str:
        try:
            body=self.func["body"]
            env={p["name"]:p["type"] for p in self.func["parameters"]}
            need(self.guarantees_return(body),"not every required execution path returns")
            params=", ".join(argument_name(p["name"])+": "+native_type(p["type"],self.abi)
                             for p in self.func["parameters"])
            signature="pub fn "+function_name(self.qid)+"("+params+") -> "+native_type(self.result,self.abi)
            return signature+" {\n"+"\n".join(self.statements(body,env))+"\n}"
        except (KeyError,TypeError,AttributeError,RecursionError) as err:
            raise RenderError("malformed typed IR") from err


def render_reviewed(ir:Obj,abi:Obj,layout:Obj,sources:dict[str,bytes],*,
                    expected_ir_sha256:str,expected_abi_sha256:str)->tuple[str,Obj]:
    """Bind all render inputs to independently reviewed bytes. Only narrow IR."""
    need(sha(canonical(ir))==expected_ir_sha256 and sha(canonical(abi))==expected_abi_sha256,
         "unexpected IR/ABI digest")
    need(ir["format"]=="typed-static-ir-v1" and abi["blood_commit"]==PIN and
         abi["compiled"] is False and abi["runtime_verified"] is False,"wrong IR/ABI profile")
    need(sha(canonical(layout))==abi["layout_sha256"],"layout/ABI digest mismatch")
    # Prior IR's digest excludes newline; bind its actual historical format.
    former=json.dumps(layout,sort_keys=True,separators=(",",":")).encode()
    need(sha(former)==ir["layout_sha256"] and layout["definitions"]==ir["definitions"],"IR does not match source layout")
    roots=sorted(ir["roots"])
    need(roots and len(roots)==len(set(roots)) and set(roots)==set(ir["functions"]),"unexpected narrow function closure")
    env={}
    for m in layout["modules"]:
        need(sha(sources[m["name"]])==m["sha256"],"captured module bytes changed")
        need(not m.get("eager_initialization_quarantined",False),"quarantined initializer")
        env[m["name"]]=sources[m["name"]]
    result={}
    for q in roots:
        f=ir["functions"][q]
        renderer=Renderer(abi,ir["definitions"],ir["functions"],q,f,env[q.rpartition(".")[0]])
        result[q]=renderer.render()
    out="namespace migrant.logic\n\n"+"\n\n".join(result.values())+"\n"
    receipt={"format":"static-blood-functions-v1","blood_commit":PIN,"ir_sha256":expected_ir_sha256,
             "abi_sha256":expected_abi_sha256,"layout_sha256":abi["layout_sha256"],
             "compiled":False,"runtime_verified":False,"functions":[{"source":q,"target":function_name(q),
                  "source_sha256":ir["functions"][q]["source_sha256"],"declaration_span":ir["functions"][q]["span"],
                  "text_sha256":sha(text.encode())} for q,text in result.items()],
             "blood_sha256":sha(out.encode()), "not_verified":["source initialization","constructor execution",
                   "external typed domain admission","native compiler","differential execution"]}
    return out,receipt
