"""Static Blood rendering for the reviewed rich typed IR, not executable certification.

All runtime-bearing semantic choices are driven by typed IR operations. Package
identifiers, source/type digests, and the fixture count are accepted only at the
explicit reviewed bundle boundary. No execution of captured or generated code.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from render import Renderer, RenderError, native_type, function_name, canonical

class RenderRefusal(ValueError): pass

HERE=Path(__file__).resolve().parents[1]
IR_PIN="7990599c38dcff073e57f2d875db37b27b6bac430f63d21c1cdb475a581fe96a"
def digest(b): return hashlib.sha256(b).hexdigest()
def stable(obj): return (json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()
def require(ok,why):
    if not ok: raise RenderRefusal(why)
def optional(t):
    if t["kind"]=="union":
        items=t["items"]; others=[x for x in items if x["kind"]!="none"]
        if len(items)==2 and len(others)==1: return others[0]
    return None

def seq(t): return t["kind"] in {"sequence","list","tuple"}
def sett(t): return t["kind"] in {"set","frozenset"}
def nt(typ,abi):
    if typ["kind"]=="set": return nt({"kind":"frozenset","item":typ["item"]},abi)
    if typ["kind"]=="list": return nt({"kind":"tuple","item":typ["item"]},abi)
    return native_type(typ,abi)
def p(name):
    require(type(name) is str and name.isidentifier() and name.isascii(),"invalid local identifier")
    return "p_"+name
def primitive(t): return t["kind"] in ("bool","int","str")
def wrapped(x): return "("+x+")"

class Helpers:
    """Only the concrete typed operators demanded by these function bodies."""
    def __init__(self,abi,defs):
        self.abi=abi; self.defs=defs; self.functions={}
    def name(self,op,t):
        return "rich_"+op+"_"+digest(stable(t))[:16]
    def eq(self,t,a,b):
        if primitive(t): return f"{a} == {b}"
        if sett(t):
            require(primitive(t["item"]),"only primitive set members")
            return f"{a} == {b}"
        if t["kind"]=="ref" and self.defs[t["name"]]["kind"]=="enum": return f"{a} == {b}"
        return f"{self.eqhelper(t)}({a}, {b})"
    def eqhelper(self,t):
        name=self.name("eq",t)
        if name in self.functions: return name
        ty=nt(t,self.abi)
        if t["kind"]=="ref":
            d=self.defs[t["name"]]; sym=self.abi["symbols"][t["name"]]
            require(d["kind"]=="record" and not d["deferred_methods"],"unproved record equality")
            require(len(d["fields"])==len(sym["fields"]),"record field coverage mismatch")
            predicates=[]
            for field,target in zip(d["fields"],sym["fields"]):
                require(field["name"]==target["source"],"record field order mismatch")
                f=target["target"]; predicates.append(self.eq(field["type"],"a."+f,"b."+f))
            body="    "+" && ".join("("+x+")" for x in predicates) if predicates else "    true"
        elif seq(t):
            eql=self.eq(t["item"],"a[i]","b[i]")
            body=f"    if a.len() != b.len() {{ return false }}\n    for i in 0..a.len() {{ if !({eql}) {{ return false }} }}\n    true"
        else: raise RenderRefusal("unknown structural equality type")
        self.functions[name]=f"fn {name}(a: {ty}, b: {ty}) -> bool {{\n{body}\n}}\n"
        return name
    def membership(self,t,xs,x):
        if sett(t):
            require(primitive(t["item"]),"unknown set member equality/hash")
            return f"{wrapped(xs)}.contains({x})"
        require(seq(t),"membership receiver not sequence/set")
        ty=nt(t["item"],self.abi); name=self.name("member",t)
        eq=self.eq(t["item"],"x","y")
        self.functions[name]=f"fn {name}(items: {nt(t,self.abi)}, x: {ty}) -> bool {{\n    for y in items {{ if {eq} {{ return true }} }}\n    false\n}}\n"
        return f"{name}({xs}, {x})"
    def sethelper(self,op,t):
        # Hash/iteration semantics restricted to the approved typed primitive sets.
        require(sett(t) and t["item"]["kind"] in {"str","int","bool"},"non-primitive set operation")
        ty=nt(t,self.abi); itemty=nt(t["item"],self.abi)
        name=self.name(op,{"kind":"frozenset","item":t["item"]})
        if name in self.functions: return name
        clone="x.clone()" if itemty=="str" else "x"
        if op=="overlap":
            body="    for x in b.items_view() { if a.contains(x) { return true } }\n    false"; out="bool"
        elif op=="intersection":
            body=f"    let out = std.Set.with_capacity<{itemty}>(b.len())\n    for x in b.items_view() {{ if a.contains(x) {{ out.insert({clone}); }} }}\n    out"; out=ty
        elif op=="difference":
            body=f"    let out = std.Set.with_capacity<{itemty}>(a.len())\n    for x in a.items_view() {{ if !b.contains(x) {{ out.insert({clone}); }} }}\n    out"; out=ty
        elif op=="union":
            body=f"    let out = std.Set.with_capacity<{itemty}>(a.len() + b.len())\n    for x in a.items_view() {{ out.insert({clone}); }}\n    for x in b.items_view() {{ out.insert({clone}); }}\n    out"; out=ty
        else: raise RenderRefusal("unknown set lowering")
        self.functions[name]=f"fn {name}(a: {ty}, b: {ty}) -> {out} {{\n{body}\n}}\n"
        return name
    def render(self): return "\n".join(self.functions[n] for n in sorted(self.functions))

def semantic_helpers(abi,defs): return Helpers(abi,defs)

class RichRenderer(Renderer):
    def __init__(self,abi,definitions,function_table,qid,func,raw_source_bytes,helpers):
        super().__init__(abi,definitions,function_table,qid,func,raw_source_bytes)
        self.rich_abi=abi; self.rich_defs=definitions; self.rich_table=function_table; self.helpers=helpers
        self.names={}; self.i=0; self.f=func
    def fresh(self):
        self.i+=1; return f"rich_t{self.i}"
    def local(self,name): return self.names.get(name,p(name))
    def own_string(self,t,value):
        if primitive(t) and t["kind"]!="str": return value
        if t["kind"]=="ref" and self.rich_defs[t["name"]]["kind"]=="enum": return value
        return wrapped(value)+".clone()"
    def owned(self,n,env):
        if n["op"]=="checked-index": return self.own_string(n["type"],self.expression(n,env))
        if n["op"]=="arg" and n["name"] in self.names:
            return self.own_string(n["type"],self.expression(n,env))
        return super().owned(n,env)
    def coerce(self,n,expected,env):
        if n["op"]=="choose":
            self.verify_span(n)
            return f"(if {self.expression(n['condition'],env)} {{ {self.coerce(n['then'],expected,env)} }} else {{ {self.coerce(n['otherwise'],expected,env)} }})"
        return super().coerce(n,expected,env)
    def with_names(self,mapping,callback):
        old=self.names; self.names={**old,**mapping}
        try:return callback()
        finally:self.names=old
    def holding(self,n,env):
        x=self.expression(n,env)
        if n["op"] in ("arg","field","checked-index"):
            return "",x
        name=self.fresh(); return f"let {name} = {x}; ",name
    def collect(self,n,env):
        it=n["iterable"]; prefix,x=self.holding(it,env)
        require(seq(it["type"]) and type(n["max_count"]) is int and 0<=n["max_count"]<=32,"unproved collection bound")
        b=p(n["binder"]); outer={**env,n["binder"]:it["type"]["item"]}
        mode=n["mode"]; result=self.fresh()
        def render_parts():
            preds=[self.expression(f,outer) for f in n["filters"]]
            condition=" && ".join(wrapped(x) for x in preds) if preds else "true"
            if mode=="any":
                v=self.expression(n["element"],outer)
                return f"let {result}: bool = false; for {b} in {x} {{ if {condition} {{ if {v} {{ {result} = true; break }} }} }}; {result}"
            require(mode in ("set","tuple","list"),"unknown materialization")
            itemtype=nt(n["element"]["type"],self.rich_abi)
            container="Set" if mode=="set" else "Vec"
            v=self.owned(n["element"],outer)
            return f"let {result} = std.{container}.with_capacity<{itemtype}>({wrapped(x)}.len()); for {b} in {x} {{ if {condition} {{ {result}.{'insert' if mode=='set' else 'push'}({v}); }} }}; {result}"
        return "{ "+prefix+self.with_names({n["binder"]:b},render_parts)+" }"
    def expr_impl(self,n,env):
        op=n["op"]
        if op=="arg" and n["name"] in self.names:
            require(n["name"] in env and env[n["name"]]==n["type"],"local type mismatch")
            return self.local(n["name"])
        if op=="enum":
            t=n["type"]; require(t=={"kind":"ref","name":n["name"]},"enum type mismatch")
            sym=self.rich_abi["symbols"][n["name"]]
            choices=[v["target"] for v in sym["variants"] if v["source"]==n["member"]]
            require(sym["kind"]=="enum" and len(choices)==1,"unknown enum member")
            return nt(t,self.rich_abi)+"."+choices[0]
        if op=="length":
            require(n["interval"]==[0,32],"length interval mismatch")
            return f"({self.expression(n['value'],env)}).len().to_i64()"
        if op=="truth":
            x=n["value"]; t=x["type"]
            if x["op"]=="set-op" and x["operator"]=="intersect":
                name=self.helpers.sethelper("overlap",x["left"]["type"])
                return f"{name}({self.expression(x['left'],env)}, {self.expression(x['right'],env)})"
            value=self.expression(x,env)
            if seq(t) or sett(t) or t["kind"]=="mapping": return f"(!{wrapped(value)}.is_empty())"
            if t["kind"]=="int": return f"({value} != 0)"
            if t["kind"]=="str": return f"({value}.len() != 0)"
            if t["kind"]=="none": return "false"
            raise RenderRefusal("unknown native truth")
        if op in {"identity","not-identical","less","at-least","greater","at-most","not-equal"}:
            a,b=n["left"],n["right"]; require(a["type"]==b["type"],"heterogeneous comparison")
            t=a["type"]
            if op in ("identity","not-identical"):
                require(t["kind"]=="ref" and self.rich_defs[t["name"]]["kind"]=="enum","identity outside nominal enum")
            else: require(t["kind"]=="int","non-integer ordered/equality comparison")
            sign={"identity":"==","not-identical":"!=","less":"<","at-least":">=","greater":">","at-most":"<=","not-equal":"!="}[op]
            return f"({self.expression(a,env)} {sign} {self.expression(b,env)})"
        if op=="collect": return self.collect(n,env)
        if op=="set-op":
            require(type(n["max_count"]) is int and 0<=n["max_count"]<=32,"unproved set cardinality")
            operator={"union":"union","difference":"difference","intersect":"intersection"}.get(n["operator"])
            require(operator is not None,"unknown set op")
            t=n["left"]["type"]; require(sett(t) and sett(n["right"]["type"]) and t["item"]==n["right"]["type"]["item"],"set type mismatch")
            name=self.helpers.sethelper(operator,t)
            return f"{name}({self.expression(n['left'],env)}, {self.expression(n['right'],env)})"
        if op=="membership":
            # AST IR evaluates value first, then container; hold them once in
            # that order when either is not a plain, immutable value.
            pre1,a=self.holding(n["left"],env); pre2,b=self.holding(n["right"],env)
            v=self.helpers.membership(n["right"]["type"],b,a)
            if n["negate"]: v="!("+v+")"
            return "{ "+pre1+pre2+v+" }" if pre1 or pre2 else v
        if op=="map-get":
            x=n["mapping"]; require(x["type"]["kind"]=="mapping","typed map needed")
            pre1,m=self.holding(x,env); pre2,k=self.holding(n["index"],env)
            default=self.fresh(); pre3=f"let {default} = {self.owned(n['default'],env)}; "
            return "{ "+pre1+pre2+pre3+f"{wrapped(m)}.lookup({k}).unwrap_or(move {default})"+" }"
        if op=="empty-set":
            item=nt(n["type"]["item"],self.rich_abi)
            return f"std.Set.new<{item}>()"
        if op=="checked-index":
            i=n["index"]; bound=n["proven_min_length"]
            require(i["op"]=="literal" and type(i["value"]) is int and 0<=i["value"]<bound<=32,"unproved native index")
            return f"{wrapped(self.expression(n['seq'],env))}[{i['value']}u64]"
        if op=="invoke":
            q=n["callee"]; f=self.rich_table.get(q);require(f is not None,"missing callable declaration")
            require(len(n["args"])==len(f["parameters"]) and n["type"]==f["return"],"call signature mismatch")
            # Each supplied value is evaluated once and passed as a read borrow.
            return f"{function_name(q)}("+", ".join(self.expression(x,env) for x in n["args"])+")"
        if op=="fixed-tuple":
            require(len(n["parts"])>=2,"fixed product arity")
            return "("+", ".join(self.owned(x,env) for x in n["parts"])+")"
        if op=="to-tuple":
            require(seq(n["value"]["type"]),"tuple requires ordered sequence")
            return self.owned(n["value"],env)
        if op=="concat-tuples":
            require(type(n["max_count"]) is int and 0<=n["max_count"]<=32,"unproved concat count")
            temp=self.fresh(); item=nt(n["type"]["item"],self.rich_abi)
            pieces=[f"let {temp} = std.Vec.with_capacity<{item}>({n['max_count']}u64); "]
            for part in n["parts"]:
                prefix,x=self.holding(part,env); elem=self.fresh()
                pieces.extend([prefix,f"for {elem} in {x} {{ {temp}.push({self.own_string(part['type']['item'],elem)}); }}; "])
            return "{ "+"".join(pieces)+temp+" }"
        if op=="is-none":
            val=self.expression(n["value"],env)
            require(optional(n["value"]["type"]) is not None,"None identity outside option")
            return f"{wrapped(val)}.{'is_some' if n['negate'] else 'is_none'}()"
        if op=="literal" and n["type"]["kind"]=="none":
            raise RenderRefusal("None without contextual optional type")
        if op=="choose":
            raise RenderRefusal("choose needs contextual native return type")
        return super().expr_impl(n,env)

    def statements(self,body,env,indent=1):
        require(1<=indent<=64,"statement nesting")
        out=[]; pad="    "*indent
        for st in body:
            self.verify_span(st); op=st["op"]
            if op=="bind":
                e=st["value"]; names=st["names"]; ty=e["type"]
                require(len(set(names))==len(names) and not any(n in env for n in names),"local reassignment")
                value=self.owned(e,env)
                if st["unpack"]:
                    require(ty["kind"]=="tuple-fixed" and len(names)==len(ty["items"]),"product binding arity")
                    tmp=self.fresh(); out.append(pad+f"let {tmp} = {value}")
                    for name,t,i in zip(names,ty["items"],range(len(names))):
                        out.append(pad+f"let {p(name)}: {nt(t,self.rich_abi)} = {tmp}.{i}")
                        env[name]=t
                else:
                    require(len(names)==1,"local binding arity")
                    name=names[0]; out.append(pad+f"let {p(name)}: {nt(ty,self.rich_abi)} = {value}"); env[name]=ty
            elif op=="ordered-for":
                e=st["iterable"]; t=e["type"]
                require(seq(t) and st["binder"] not in env,"unknown loop binder")
                bx=p(st["binder"]); outer={**env,st["binder"]:t["item"]}
                out.append(pad+f"for {bx} in {self.expression(e,env)} {{")
                out+=self.with_names({st["binder"]:bx},lambda:self.statements(st["body"],outer,indent+1))
                out.append(pad+"}")
            elif op=="if":
                cond=st["condition"]; raw=cond.get("value",{})
                if cond["op"]=="is-none" and raw.get("op")=="arg":
                    payload=optional(raw["type"])
                    require(cond["negate"] and payload is not None and not st["otherwise"],"unsupported narrowing shape")
                    name=raw["name"]; scoped=self.fresh(); outer={**env,name:payload}
                    out.append(pad+f"if {self.expression(raw,env)} is .Some({scoped}) {{")
                    out+=self.with_names({name:scoped},lambda:self.statements(st["then"],outer,indent+1))
                    out.append(pad+"}")
                else:
                    out+=super().statements([st],env,indent)
            else:
                out+=super().statements([st],env,indent)
        return out

ABI_PIN="0c2de3ec8171027c0eb29eac7dcbb18cc2eb45db3161553f911e1789fbfbaa8b"
LAYOUT_PIN="bfa03666245d1f3b0524caf44f8958bf145de8eda572d7f179ee3bd99ecb13c2"
def render_bundle(abi,program,sources):
    """Only this exact independently reviewed rich IR bundle. No trust-by-self-hash."""
    require(digest(canonical(program))==IR_PIN,"unexpected rich IR digest")
    require(digest(canonical(abi))==ABI_PIN and abi["layout_sha256"]==LAYOUT_PIN,"unexpected native ABI digest")
    require(program["format"]=="typed-static-rich-ir-v1" and not program["blood_executed"] and not program["source_executed"],"wrong pinned IR format")
    layout_raw=(HERE/"schema/layout.json").read_bytes()
    require(digest(layout_raw)==LAYOUT_PIN,"unexpected schema digest")
    layout=json.loads(layout_raw)
    require(layout["definitions"]==program["definitions"] and digest(stable(layout)[:-1])==program["layout_sha256"],"rich IR/schema mismatch")
    mods={m["name"]:m for m in layout["modules"]}
    require(set(sources)==set(mods),"incomplete source set")
    require(all(digest(raw)==mods[mod]["sha256"] and not mods[mod].get("eager_initialization_quarantined",False)
                for mod,raw in sources.items()),"source digest mismatch or quarantined module")
    helpers=Helpers(abi,program["definitions"]); funcs=program["functions"]; bodies={}; names=[]
    for q,f in sorted(funcs.items()):
        mod=q.rsplit(".",1)[0]; emitter=RichRenderer(abi,program["definitions"],funcs,q,f,sources[mod],helpers)
        body=emitter.render(); bodies[q]=body
        names.append({"source":q,"target":function_name(q),"source_sha256":f["source_sha256"],"body_sha256":digest(body.encode())})
    result="namespace migrant.logic\n\n"+helpers.render()+"\n\n"+"\n\n".join(bodies.values())+"\n"
    ir_receipt=json.loads((HERE/"lower_decide/receipt.json").read_bytes()); r_sha=digest((HERE/"lower_decide/receipt.json").read_bytes())
    require(r_sha=="c3794a934626c6cb4c48de79f52fff73b4d2b1905f0d815b19c43ee64bb667f0","unexpected static expectation receipt")
    require(ir_receipt["ir_sha256"]==IR_PIN and sum(ir_receipt["counts"].values())==21,"rich observation receipt mismatch")
    output={"kind":"native-rich-static-candidate-v1","namespace":"migrant.logic","blood_commit":abi["blood_commit"],
            "ir_sha256":IR_PIN,"abi_sha256":ABI_PIN,"layout_sha256":LAYOUT_PIN,"source_executed":False,
            "blood_executed":False,"compiled":False,"static_expectations":21,"static_expectation_receipt_sha256":r_sha,
            "functions":names,"helpers":sorted(helpers.functions),"blood_sha256":digest(result.encode()),
            "unverified":["Blood grammar and ownership compiler checks","source and native differential","performance"]}
    return result,output
