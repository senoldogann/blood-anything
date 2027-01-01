"""Array-project raw-receipt, binding, graph and pure lowering regressions.

Fixture records are built independently alongside annotated source fragments.
These tests do not invoke TypeScript or execute the captured source modules.
"""
import copy
import unittest
from blood_anything import typescript_array_project as b
from blood_anything import typescript_array_project_syntax as s
from blood_anything import data_ir as ir
from blood_anything.python_source import UnsupportedSource
from blood_anything.frontend import FrontendUnavailable
from dataclasses import dataclass
import hashlib
import json
from blood_anything.evidence import Observation

@dataclass(frozen=True)
class Mark:
    key:str
    node:object
@dataclass(frozen=True)
class Tree:
    tag:str
    pieces:tuple
    values:tuple
def N(tag, *pieces, **values):
    return Tree(tag, pieces, tuple(values.items()))
def M(key,node):
    return Mark(key,node)
def name(word):
    return N("name",word,text=word)
def ty(t,readonly):
    return N("type", "readonly " if readonly else "", M("element",N("element-type",t,text=t,kind="number" if t=="number" else "name")),"[]",kind="readonly-array" if readonly else "array")
def param(word,t):
    return N("parameter",M("name",name(word)),": ",M("type",ty(t,True)))
def call(word,*args):
    return N("call",M("callee",name(word)),"(",*separated("args",args),")")
def method(recv,word,*args):
    return N("member-call",M("receiver",recv),".",M("member",name(word)),"(",*separated("args",args),")")
def separated(key,items):
    out=[]
    for i,item in enumerate(items):
        if i:out.append(", ")
        out.append(M(key+"[]",item))
    return out
def newset(arg):
    return N("new","new ",M("callee",name("Set")),"(",M("args[]",arg),")")
def distinct(arg):
    return method(name("Array"),"from",newset(arg))
def ret(value):
    return N("return","return ",M("value",value),";")
def immut(word,value):
    return N("const","const ",M("name",name(word))," = ",M("init",value),";")
def arrow(word,predicate,block):
    return N("arrow",M("param",name(word))," => ","{\n    return " if block else "",M("body",predicate),";\n  }" if block else "",form="return-block" if block else "expr")
def fn(word,params,expr,local=None, exported=True, t="T"):
    items=["export " if exported else "", "function ", M("name",name(word))]
    if t is not None:items+=["<",M("type_parameter",name(t)),">"]
    items+=["(",*separated("params",[param(p,t or "number") for p in params]),"): ",M("result",ty(t or "number",False))," {\n  "]
    if local:items += [M("body[]",local),"\n\n  "]
    items+=[M("body[]",ret(expr)),"\n}"]
    extra={"type_parameter":None} if t is None else {}
    return N("function",*items,exported=exported,**extra)
def imp(symbol, target):
    return N("import","import { ",M("bindings[]",name(symbol))," } from ",M("module",N("module-path","'"+target+"'",text=target)),";")
def render(source, tree, pos=0):
    record={"tag":tree.tag, **dict(tree.values)}
    start=pos
    for part in tree.pieces:
        if isinstance(part,str):
            if source[pos:pos+len(part)]!=part:
                raise ValueError("fixture differs at source offset %d: %r" % (pos,part))
            pos+=len(part)
        else:
            child,pos=render(source,part.node,pos)
            if part.key.endswith("[]"):record.setdefault(part.key[:-2],[]).append(child)
            else:record[part.key]=child
    record["span"]=[start,pos]
    return record,pos
def stringify(tree):
    return "".join(p if isinstance(p,str) else stringify(p.node) for p in tree.pieces)
def manual(source, imports, funcs):
    pos=0
    def records(trees):
        nonlocal pos
        lst=[]
        for tree in trees:
            start=source.index(stringify(tree),pos)
            rec,pos=render(source,tree,start)
            lst.append(rec)
        return lst
    raw=source.encode("ascii")
    return dict(schema_version=1,profile="typescript/bounded-array-project/v1",status="admitted",parser_version="6.0.3",
                source_bytes=len(raw),source_sha256=hashlib.sha256(raw).hexdigest(),
                imports=records(imports),functions=records(funcs))
def observe(doc):
    return Observation((json.dumps(doc,separators=(",",":"))+"\n").encode("ascii"),b"",0)
def five(names):
    root,minus,both,join,uniq=names
    a,b,p,q="arr1","arr2","firstArr","secondArr"
    def F(name,keep):
        it="item";sp="secondSet"
        has=method(name_(sp),"has",name_(it))
        pred=has if keep else N("not","!",M("value",has))
        return fn(name,[p,q],method(name_(p),"filter",arrow(it,pred,keep)),immut(sp,newset(name_(q))))
    name_=name
    return {root:([imp(n,"./"+n+".ts") for n in (minus,both,join)],
                    [fn(root,[a,b],call(minus,call(join,name(a),name(b)),call(both,name(a),name(b))))]),
            minus:([],[F(minus,False)]),both:([],[F(both,True)]),
            join:([imp(uniq,"./"+uniq+".ts")],[fn(join,[a,b],call(uniq,method(name(a),"concat",name(b))))]),
            uniq:([],[fn(uniq,["arr"],distinct(name("arr")))])}
def project_parts(defs,sources=None):
    files=[]; replies=[]; docs=[]
    for n,(imports,funcs) in defs.items():
        src=sources[n] if sources else "\n".join(stringify(t) for t in imports+funcs)+"\n"
        doc=manual(src,imports,funcs);docs.append(doc)
        files.append(b.ProjectFile("src/array/"+n+".ts",src.encode("ascii")));replies.append(observe(doc))
    return tuple(files),tuple(replies),docs
def runproject(defs,root,sources=None):
    files, observations,_=project_parts(defs,sources)
    return b.admit_ts_array_project(files,observations,"src/array/"+root+".ts",root,ir.TsArrayDomain(2,32,9999))

FIXTURE_MODULES = {n: "\n".join(stringify(item) for item in imports + funcs) + "\n"
                   for n,(imports,funcs) in five(("xor","difference","intersection","union","uniq")).items()}
class Adverse(unittest.TestCase):
    def setUp(self):
        self.names=("xor","difference","intersection","union","uniq")
        self.defs=five(self.names)
        self.files,self.obs,self.docs=project_parts(self.defs,FIXTURE_MODULES)
        self.d=ir.TsArrayDomain(2,32,9999)
    def admit(self,fs=None,rs=None,entry="src/array/xor.ts",fn="xor"):
        return b.admit_ts_array_project(self.files if fs is None else fs,self.obs if rs is None else rs,entry,fn,self.d)
    def test_artifact_is_stable_and_qualified(self):
        got=self.admit(); self.assertEqual(got,self.admit(self.files[::-1],self.obs[::-1]))
        self.assertEqual(sum(m.size for m in got.modules),sum(len(f.raw) for f in self.files))
        self.assertEqual([(z.name,z.calls) for z in got.declarations],
                         [("difference",()),("intersection",()),("union",(3,)),("uniq",()),("xor",(0,2,1))])
        self.assertEqual(len([v for m in got.modules for v in m.imports]),4)
        self.assertEqual(got.program.functions[0].body,ir.Let(ir.Ref(1),ir.MembershipFilter(ir.Ref(0),ir.Ref(2),False)))
        self.assertEqual(got.program.functions[1].body,ir.Let(ir.Ref(1),ir.MembershipFilter(ir.Ref(0),ir.Ref(2),True)))
        self.assertEqual(got.program.functions[2].body,ir.Call(3,(ir.VecConcat(ir.Ref(0),ir.Ref(1)),)))
        self.assertEqual(got.program.functions[3].body,ir.StableDistinct(ir.Ref(0)))
        self.assertEqual(got.program.functions[4].body,ir.Call(0,(ir.Call(2,(ir.Ref(0),ir.Ref(1))),ir.Call(1,(ir.Ref(0),ir.Ref(1))))))
        renamed=runproject(five(("a","b","c","d","e")),"a")
        self.assertEqual(renamed.program.root,0)
        self.assertEqual(renamed.declarations[0].calls,(1,3,2))
    def test_each_outside_domain_or_forged_source_is_visible(self):
        changes=[
            (0,lambda x:x+"extra();"),(1,lambda x:x.rstrip()+" export const pending = 1;"),
            (3,lambda x:x.replace("./uniq.ts","../uniq.ts")),(3,lambda x:x.replace("./uniq.ts","././uniq.ts")),
            (3,lambda x:x.replace("./uniq.ts","package")),(3,lambda x:x.replace("{ uniq }","{ uniq as foo }")),
            (3,lambda x:x.replace("import {","import type {")),(3,lambda x:x.replace("from './uniq.ts'","from './uniq.ts' with {}")),
            (4,lambda x:x.replace("export function","export async function")),(4,lambda x:x.replace("new Set","new Set<number>")),
            (1,lambda x:x.replace("return firstArr","return\n firstArr")),(2,lambda x:x.replace("return secondSet.has","return/*\n*/ secondSet.has")),
            (1,lambda x:x.replace("item =>","item\n=>")),(0,lambda x:x+"\n//# sourceMappingURL=other.map\n"),
            (1,lambda x:x.replace("secondSet.has","secondSet.has.bind")),(4,lambda x:x.replace("Array.from","globalThis.Array.from")),
            (4,lambda x:x.replace("new Set(arr)","new Set(arr.map(x => x))")),(4,lambda x:x+"\n/*"),
            (0,lambda x:x.replace("import {","import { /* safety */",1)), # valid edit still makes old spans stale
            (0,lambda x:x.replace("export function", "export /* @ts-nocheck */ function")),
            (0,lambda x:x+"\x00"),(4,lambda x:x+"Z"*5000),
        ]
        for i,mutate in changes:
            original=self.files[i].raw.decode(); raw=mutate(original).encode()
            self.assertNotEqual(raw,self.files[i].raw)
            d=dict(self.docs[i],source_bytes=len(raw),source_sha256=hashlib.sha256(raw).hexdigest())
            with self.subTest(path=self.files[i].path,change=raw[-30:]):
                with self.assertRaises((FrontendUnavailable,UnsupportedSource)):s.decode_ts_array_module_response(observe(d),raw)
    def test_exact_protocol_and_correspondence(self):
        raw=self.files[0].raw
        def change_path(d,path,value):
            target=d
            for field in path[:-1]:target=target[field]
            target[path[-1]]=value
        changes=[
            (("functions",0,"exported"),1),(("functions",0,"name","text"),"else"),(("functions",0,"params",0,"name","text"),"arr2"),
            (("imports",0,"span",0),False),(("imports",0,"span",0),0.0),(("imports",0,"span",1),5),
            (("imports",0,"module","text"),"./elsewhere.ts"),(("imports",0,"bindings"),[]),
            (("imports",),[]),(("functions",),[]),(("functions",0,"body"),[]),
            (("functions",0,"type_parameter"),None),(("functions",0,"result","element","text"),"X"),
            (("functions",0,"body",0,"value","callee","text"),"intersection"),(("source_bytes",),len(raw)+1),
            (("source_sha256",),"0"*64),(("schema_version",),True),(("parser_version",),"0.0.0"),
            (("status",),"verified"),(("profile",),"typescript/bounded-data-function/v1"),
        ]
        for path,value in changes:
            d=copy.deepcopy(self.docs[0]); change_path(d,path,value)
            with self.subTest(path=path):
                with self.assertRaises(FrontendUnavailable):s.decode_ts_array_module_response(observe(d),raw)
        bad=[self.obs[0].stdout.replace(b'"schema_version":1',b'"schema_version":1,"schema_version":1'),
             self.obs[0].stdout[:-1],b"{}\r\n",b" "+self.obs[0].stdout,self.obs[0].stdout+b"\n",
             b"{"+b" "*65536+b"}\n",b'{"version":NaN}\n',b"\xff\n"]
        for output in bad:
            with self.assertRaises(FrontendUnavailable):s.decode_ts_array_module_response(Observation(output,b"",0),raw)
        for o in [Observation(b"",b"",1),Observation(b"",b"err",0),Observation(b"",b"",True),Observation(b"",b"",0,"exec")]:
            with self.assertRaises(FrontendUnavailable):s.decode_ts_array_module_response(o,raw)
        with self.assertRaises(UnsupportedSource):
            s.decode_ts_array_module_response(observe({k:v for k,v in dict(self.docs[0],status="unsupported",reason="outside grammar").items() if k not in ("imports","functions")}),raw)
        with self.assertRaises(FrontendUnavailable):
            s.decode_ts_array_module_response(observe(dict(schema_version=1,profile=s.PROFILE,status="not_run",reason="compiler absent")),raw)
    def test_module_graph_and_identity_negatives(self):
        fs,os=self.files,self.obs
        for invalid in [fs[:-1],fs+(fs[0],),fs[:1]*17,
                        (b.ProjectFile("../xor.ts",fs[0].raw),)+fs[1:],
                        (b.ProjectFile("src//xor.ts",fs[0].raw),)+fs[1:],
                        (b.ProjectFile("/src/array/xor.ts",fs[0].raw),)+fs[1:],
                        (b.ProjectFile("src/array/ajax.ts",b""),)+fs[1:],
                        fs+(b.ProjectFile("src/array/XOR.ts",fs[0].raw),)]:
            responses=os[:len(invalid)] if len(invalid)<=len(os) else (os*4)[:len(invalid)]
            with self.assertRaises((UnsupportedSource,FrontendUnavailable)):self.admit(invalid,responses)
        with self.assertRaises(UnsupportedSource):self.admit(entry="src/array/missing.ts")
        with self.assertRaises(UnsupportedSource):self.admit(fn="then")
        with self.assertRaises(FrontendUnavailable):self.admit(fs,os[::-1])
        extra={"orphan":([],[fn("free",["x"],distinct(name("x")))])}
        with self.assertRaises(UnsupportedSource):runproject({**self.defs,**extra},"xor")
        defs=five(self.names)
        imports,funcs=defs["uniq"]; defs["uniq"]=([imp("xor","./xor.ts")],funcs)
        with self.assertRaisesRegex(UnsupportedSource,"cyclic module"):runproject(defs,"xor")
        defs=five(self.names); im,ffs=defs["xor"]
        defs["xor"]=(im+[imp("uniq","./uniq.ts")],ffs)
        with self.assertRaisesRegex(UnsupportedSource,"unused dependency"):runproject(defs,"xor")
        defs=five(self.names); defs["xor"]=([imp("diff","./difference.ts")]+im[1:],ffs)
        with self.assertRaisesRegex(UnsupportedSource,"unresolved"):runproject(defs,"xor")
        defs=five(self.names); defs["xor"]=(im+[im[1]],ffs)
        with self.assertRaisesRegex(UnsupportedSource,"repeated sibling"):runproject(defs,"xor")
    def test_lexical_and_effect_negatives(self):
        n=name
        def root(expr,loc=None,ps=("a","b"),t="T"):
            return {"root":([],[fn("root",list(ps),expr,loc,t=t)])}
        def filt(c,pred,loc):
            return root(method(n("a"),"filter",arrow(c,pred,False)),loc)
        s=immut("keys",newset(n("b")))
        bad=[
            root(call("root",n("a"),n("b"))),root(call("missing",n("a"))),
            root(distinct(n("a")),ps=("a","a")),root(distinct(n("a")),ps=("a","Array")),
            root(distinct(n("a")),ps=("Set","b")),root(distinct(n("a")),ps=("T","b")),
            root(distinct(n("a")),ps=("root","b")),root(method(n("b"),"from",newset(n("a")))),
            root(newset(n("a"))),root(n("keys"),s),root(distinct(n("a")),s),
            filt("a",method(n("keys"),"has",n("a")),s),
            filt("keys",method(n("keys"),"has",n("keys")),s),
            filt("x",method(n("notKeys"),"has",n("x")),s),
            filt("x",method(n("keys"),"has",n("a")),s),
            filt("x",method(n("keys"),"has",n("x")),immut("keys",newset(n("keys")))),
            filt("x",method(n("keys"),"has",n("x")),immut("b",newset(n("a")))),
            filt("x",method(n("keys"),"has",n("x")),immut("keys",call("from",n("b")))),
            root(method(n("a"),"sort",n("b"))),
            root(call("root",n("a"))),root(distinct(n("global"))),
        ]
        for defs in bad:
            with self.assertRaises(UnsupportedSource):runproject(defs,"root")
        for defs in [{"root":([],[fn("root",["a","b"],distinct(n("a"))),fn("dead",["x"],distinct(n("x")),exported=False)])},
                     {"root":([],[fn("root",["a","b"],call("other",n("a"))),fn("other",["x"],distinct(n("x")),exported=False,t=None)])}]:
            with self.assertRaises(UnsupportedSource):runproject(defs,"root")
    def test_equal_local_names_have_separate_identities(self):
        def m(n):
            return ([],[fn("wrap",["x"],distinct(name("x")),exported=False),fn(n,["x"],call("wrap",name("x")))])
        defs={"root":([imp("a","./a.ts"),imp("b","./b.ts")],[fn("root",["x","y"],method(call("a",name("x")),"concat",call("b",name("y"))))]),"a":m("a"),"b":m("b")}
        got=runproject(defs,"root")
        self.assertEqual([(d.ordinal,d.calls) for d in got.declarations],[(0,()),(1,(0,)),(2,()),(3,(2,)),(4,(1,3))])
    def test_immutable_receipt_and_syntax(self):
        x=s.decode_ts_array_module_response(self.obs[0],self.files[0].raw)
        with self.assertRaises(TypeError):x.functions[0]["name"]["text"]="different"
        with self.assertRaises((AttributeError,TypeError)):self.admit().modules[0].size=12


class SidecarAlignment(unittest.TestCase):
    def test_exact_v1_has_no_trailing_comma(self):
        for config,transform in [
            (([],[fn("root",["a","b"],distinct(name("a")))]),lambda src:src.replace("b: readonly T[])","b: readonly T[],)")),
            (([imp("other","./foo.ts")],[fn("root",["a","b"],call("other",name("a")))]),lambda src:src.replace("{ other }","{ other, }")),
            (([],[fn("root",["a","b"],distinct(name("a")))]),lambda src:src.replace("Set(a)","Set(a,)")),
        ]:
            src="\n".join(stringify(v) for part in config for v in part)
            changed=transform(src);self.assertNotEqual(src,changed)
            with self.assertRaises((FrontendUnavailable,UnsupportedSource)):s._records(changed.encode())
    def test_contextual_type_parameter_rejections(self):
        for keyword in "asserts infer is keyof satisfies unique".split():
            with self.subTest(keyword=keyword):
                f=fn("root",["a","b"],distinct(name("a")),t=keyword)
                with self.assertRaises(UnsupportedSource):runproject({"root":([],[f])},"root")


class Limits(unittest.TestCase):
    def test_depth_counts_entire_neutral_tree(self):
        exp=name("source")
        for _ in range(30): exp=method(exp,"concat",name("source"))
        f=fn("grow",["source"],exp)
        src=stringify(f); doc=manual(src,[],[f])
        with self.assertRaises((FrontendUnavailable,UnsupportedSource)):s.decode_ts_array_module_response(observe(doc),src.encode())
    def test_typescript_keywords_cannot_be_generic_binders(self):
        for keyword in ["any","string","symbol","bigint","object","unknown","never","boolean","intrinsic"]:
            with self.subTest(keyword=keyword):
                f=fn("root",["a","b"],distinct(name("a")),t=keyword)
                with self.assertRaises(UnsupportedSource):runproject({"root":([],[f])},"root")

