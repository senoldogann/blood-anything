"""Static typed literal batch and target-output frame verifier for LQ1.

No source execution, no subprocess, no expected results in the generator API.
"""
from pathlib import Path
import hashlib
import json
import re
import sys
H=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(H/"wire"))
sys.path.insert(0,str(H/"native_functions"))
from codec import Codec, TransportRefusal, dump, fail
from domain import admission_for, PredictedSourceError
from run_static import SIGNATURES, tag_fixture, M,S,R, bounds, load
from render import native_type,function_name

ABI_SHA="0c2de3ec8171027c0eb29eac7dcbb18cc2eb45db3161553f911e1789fbfbaa8b"
LAYOUT_SHA="bfa03666245d1f3b0524caf44f8958bf145de8eda572d7f179ee3bd99ecb13c2"
MAX_CASES=128
MAX_BATCH=MAX_CASES*(4096+128+1)
ID=re.compile(r"[A-Za-z0-9._:-]{1,128}")
ROOTS={name:(R if name in ("halves_outcome","keep_other_verdict") else S)+name
       for name in SIGNATURES}

def sha(x): return hashlib.sha256(x).hexdigest()
layout,ldigest=load(H/"schema/layout.json")
ABI,adigest=load(H/"native_schema/abi.json")
if ldigest!=LAYOUT_SHA or adigest!=ABI_SHA: fail("unreviewed ABI/layout")
DEFINITIONS=layout["definitions"]
def validate_abi(defs,abi):
    if sha(json.dumps(abi,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode()+b'\n')!=ABI_SHA:
        fail("unreviewed ABI data")
    if defs!=DEFINITIONS: fail("unreviewed source schema data")

def blood_string(s):
    if type(s) is not str or any(not (' '<=ch<='~' or ch in "\t\n") for ch in s): fail("nonliteral text")
    return json.dumps(s,ensure_ascii=True).replace("$","$$")

def load_inputs():
    # Separate sanitized input-only files produced by independent harness owner.
    a,_=load(H/"native_harness/upstream-inputs.json")
    b,_=load(H/"native_harness/extra-inputs.json")
    if type(a) is not list or type(b) is not list: fail("invalid input fixture list")
    return a+b

def prepare(defs,cases):
    if type(cases) is not list or not 1<=len(cases)<=MAX_CASES: fail("batch size")
    gates={}; output={}; ids=set(); result=[]
    for case in cases:
        if type(case) is not dict or set(case)!={"id","root","arguments"}: fail("strict input-only case fields")
        key,root=case["id"],case["root"]
        if type(key) is not str or not ID.fullmatch(key) or key in ids: fail("invalid or duplicate case ID")
        ids.add(key)
        if type(root) is not str or root not in SIGNATURES: fail("unknown root")
        it,ir,ot,orr=SIGNATURES[root]
        if root not in gates:
            gates[root]=admission_for(defs,it,ir)
            output[root]=Codec(defs,ot,root_rule=orr,bounds=bounds())
        gate=gates[root]
        val=gate.admit(tag_fixture(it,case["arguments"],defs))
        raw=gate.codec.encode(val)
        result.append((key,root,val,sha(raw),output[root]))
    return result

class Literal:
    """Emit owned typed input temporaries. Values are already admitted."""
    def __init__(self,defs,abi): self.defs=defs; self.abi=abi; self.lines=[]; self.n=0
    def add(self,code): self.lines.append("    "+code)
    def slot(self,t,expr):
        self.n+=1; name=f"lit_{self.n}"
        self.add(f"let {name}: {native_type(t,self.abi)} = {expr}")
        return name
    def record(self,t,v):
        name=t["name"]; d=self.defs[name]; sym=self.abi["symbols"][name]
        exprs=[self.value(f["type"],x) for f,x in zip(d["fields"],v[2:])]
        fields=", ".join(f'{f["target"]}: {e}' for f,e in zip(sym["fields"],exprs))
        return f"{native_type(t,self.abi)} {{ {fields} }}"
    def value(self,t,v):
        k=t["kind"]
        if k=="int": return f"{v}i64"
        if k=="bool": return "true" if v else "false"
        if k=="str": return blood_string(v)
        if k=="ref":
            n=t["name"]; sym=self.abi["symbols"][n]; d=self.defs[n]; nt=native_type(t,self.abi)
            if d["kind"]=="record": return self.record(t,v)
            if d["kind"]=="enum":
                variant=next(x for x in sym["variants"] if x["source"]==v[2])
                return nt+"."+variant["target"]
            if d["kind"]=="alias":
                variant=next(x for x in sym["variants"] if x["source"]==v[1])
                target=nt+"."+variant["target"]
                return target if variant["payload_field"] is None else target+"("+self.record({"kind":"ref","name":v[1]},v)+")"
            fail("unsupported native nominal input")
        if k in ("tuple","list","sequence","frozenset"):
            item=t["item"]; kind="Set" if k=="frozenset" else "Vec"; method="insert" if kind=="Set" else "push"
            n=len(v)-1
            base=f"std.{kind}.with_capacity<{native_type(item,self.abi)}>({n}u64)"
            target=self.slot(t,base)
            for x in v[1:]:
                val=self.slot(item,self.value(item,x))
                call=f"{target}.{method}(move {val})"
                self.add(f"if !{call} {{ return false }}" if kind=="Set" else call)
            return target
        if k=="mapping":
            key,elem=t["key"],t["value"]; n=len(v)-1
            target=self.slot(t,f"std.Map.with_capacity<{native_type(key,self.abi)}, {native_type(elem,self.abi)}>({n}u64)")
            for x,y in v[1:]:
                a=self.slot(key,self.value(key,x)); b=self.slot(elem,self.value(elem,y))
                self.add(f"{target}.insert(move {a}, move {b})")
            return target
        if k=="tuple-fixed":
            return "("+", ".join(self.value(typ,x) for typ,x in zip(t["items"],v[1:]))+")"
        fail("unsupported literal shape")

def canonical_tag(t): return hashlib.sha256(dump(t)).hexdigest()[:16]
class Serializer:
    def __init__(self,defs,abi):
        self.defs=defs; self.abi=abi; self.codes={}
    def name(self,t): return "emit_"+canonical_tag(t)
    def ensure(self,t):
        name=self.name(t)
        if name in self.codes: return name
        k=t["kind"]; out=[]; self.codes[name]=None
        def add(s): out.append("    "+s)
        def push(s): add(f"out.push({blood_string(s)})")
        def child(typ,v):
            fn=self.ensure(typ)
            add(f"if !{fn}(mut out, {v}, mut cells) {{ return false }}")
        def cell():
            add("if cells >= 256u64 { return false }")
            add("cells += 1u64")
        if k=="ref" and self.defs[t["name"]]["kind"]=="alias":
            q=t["name"]; sym=self.abi["symbols"][q]
            add("match value {")
            for variant in sym["variants"]:
                n=variant["source"]; vn=variant["target"]
                if variant["payload_field"] is None:
                    prefix=json.dumps(["r",n],separators=(",",":"))
                    add(f"    .{vn} => {{")
                    add("        if cells >= 256u64 { return false }")
                    add("        cells += 1u64")
                    add(f"        out.push({blood_string(prefix)})")
                    add("        out.len() <= 4096u64")
                    add("    },")
                else:
                    fn=self.ensure({"kind":"ref","name":n})
                    add(f"    .{vn}(data) => {fn}(mut out, data, mut cells),")
            add("}")
        else:
            cell()
            if k=="int":
                add("if value < -2147483648i64 || value > 2147483647i64 { return false }")
                add("std.text.push_i64(mut out, value)")
            elif k=="bool": add('out.push(if value { "true" } else { "false" })')
            elif k=="str":
                add("if value.len() > 128u64 { return false }")
                add("let bytes: [u8] = value")
                add("for b in bytes { if b < 32u8 || b > 126u8 { return false } }")
                add("std.text.push_quoted(mut out, value)")
            elif k=="ref":
                q=t["name"]; d=self.defs[q]; sym=self.abi["symbols"][q]
                if d["kind"]=="enum":
                    add("match value {")
                    for variant in sym["variants"]:
                        text=json.dumps(["e",q,variant["source"]],separators=(",",":"))
                        add(f"    .{variant['target']} => out.push({blood_string(text)}),")
                    add("}")
                elif d["kind"]=="record":
                    push(json.dumps(["r",q],separators=(",",":"))[:-1])
                    for fs,ft in zip(d["fields"],sym["fields"]):
                        push(","); child(fs["type"],"value."+ft["target"])
                    push("]")
                else: fail("unsupported serializer nominal")
            elif k=="tuple-fixed":
                push('["t"')
                for i,typ in enumerate(t["items"]):
                    push(","); child(typ,f"value.{i}")
                push("]")
            elif k in ("tuple","list"):
                add("if value.len() > 32u64 { return false }")
                push('["t"' if k=="tuple" else '["l"')
                fn=self.ensure(t["item"])
                add("for item in value {")
                add('    out.push(",")')
                add(f"    if !{fn}(mut out, item, mut cells) {{ return false }}")
                add("}")
                push("]")
            elif k=="frozenset":
                add("if value.len() > 32u64 { return false }")
                add("let pieces: std.Vec<str> = std.Vec.with_capacity<str>(value.len())")
                fn=self.ensure(t["item"])
                add("for item in value.items_view() {")
                add('    let fragment: str = ""')
                add(f"    if !{fn}(mut fragment, item, mut cells) {{ return false }}")
                add("    pieces.push(move fragment)")
                add("}")
                add("pieces.sort()")
                push('["s"')
                add('for piece in pieces { out.push(","); out.push(piece); if out.len() > 4096u64 { return false } }')
                push("]")
            else: fail("unsupported native output type")
            add("out.len() <= 4096u64")
        nt=native_type(t,self.abi)
        self.codes[name]=f"pub fn {name}(mut out: str, value: {nt}, mut cells: u64) -> bool {{\n"+"\n".join(out)+"\n}"
        return name
    def finish(self):
        return "namespace migrant.wire\n\n"+"\n\n".join(self.codes[k] for k in sorted(self.codes))+"\n"

def generate(defs,abi,cases):
    validate_abi(defs,abi)
    values=prepare(defs,cases); s=Serializer(defs,abi); functions=[]; plan=[]
    for i,(key,root,value,ish,co) in enumerate(values):
        it,_,ot,_=SIGNATURES[root]
        b=Literal(defs,abi)
        args=[b.slot(t,b.value(t,v)) for t,v in zip(it["items"],value[1:])]
        result=f"migrant.logic.{function_name(ROOTS[root])}("+", ".join(args)+")"
        b.add(f"let result: {native_type(ot,abi)} = {result}")
        prefix=co.head.decode("ascii")
        b.add(f"let out: str = {blood_string(prefix)}")
        b.add("let cells: u64 = 0u64")
        emit=s.ensure(ot); b.add(f"if !migrant.wire.{emit}(mut out, result, mut cells) {{ return false }}")
        b.add(f"out.push({blood_string(']'+chr(10))})")
        b.add("if out.len() > 4096u64 { return false }")
        b.add(f"batch.push({blood_string(key+chr(9))})")
        b.add("batch.push(out)")
        b.add(f"batch.len() <= {MAX_BATCH}u64")
        name=f"case_{i:03}"
        functions.append(f"priv fn {name}(mut batch: str) -> bool {{\n"+"\n".join(b.lines)+"\n}")
        plan.append(dict(id=key,root=root,input_sha256=ish,output_schema=co.schema.id.decode(),output_domain=co.domain_id))
    calls="\n".join(f"    if !case_{i:03}(mut batch) {{ return 65 }}" for i in range(len(values)))
    main=("pub fn main() -> u8 needs { std.sys.Stdio, std.sys.Env } fails { std.sys.IoError } {\n"
          "    if std.sys.Env.arg(0) is .Some(_) { return 64 }\n"
          '    let batch: str = ""\n'+calls+"\n    std.sys.Stdio.write_out(batch)?\n    0\n}")
    ser=s.finish(); drv="namespace migrant.driver\n\n"+"\n\n".join(functions+[main])+"\n"
    return ser,drv,dict(schema="lq1-static-native-batch-v1",abi_sha256=ABI_SHA,layout_sha256=LAYOUT_SHA,
        cases=plan,serializer_sha256=sha(ser.encode()),driver_sha256=sha(drv.encode()),source_executed=False,target_executed=False)

def parse_output(defs,cases,stdout,returncode,stderr):
    values=prepare(defs,cases)
    if type(returncode) is not int or returncode!=0 or type(stderr) is not bytes or stderr:
        fail("target process did not complete without diagnostics")
    if type(stdout) is not bytes or len(stdout)>MAX_BATCH or not stdout.endswith(b"\n"): fail("invalid target batch bytes")
    lines=stdout.split(b"\n")
    if len(lines)!=len(values)+1 or lines[-1]!=b"": fail("wrong target frame count")
    result={}
    for (key,root,_,_,co),line in zip(values,lines[:-1]):
        head=key.encode()+b"\t"
        if not line.startswith(head): fail("target case order or identity changed")
        raw=line[len(head):]+b"\n"
        co.decode(raw)
        result[key]=raw
    return result

if __name__=="__main__":
    ser,drv,plan=generate(DEFINITIONS,ABI,load_inputs())
    p=Path(__file__).resolve().parent
    (p/"serializer.blood").write_text(ser)
    (p/"driver.blood").write_text(drv)
    (p/"plan.json").write_text(json.dumps(plan,sort_keys=True,indent=2)+"\n")
