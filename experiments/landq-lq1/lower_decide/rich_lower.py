"""Finite AST-derived collection extension. All domain fixtures and names live outside this module."""
import ast
import json
from lowering import (I,B,T,ref,span,alternatives,assignable,LowerBody,LoweringRefusal,Interpreter,
                      need,sha,extract_schema,plan,Codec,TransportRefusal)
from codec import Rule
from flow_plan import bound_vars
from collections_ir import RichRefusal,values,truth,make_set,setop,key,lookup,same,index

NONE={"kind":"none"}
SEQ={"tuple","list","sequence"}
SETS={"set","frozenset"}
COL=SEQ|SETS|{"mapping","tuple-fixed"}
def item(k,t): return {"kind":k,"item":t}
def fixed(*ts): return {"kind":"tuple-fixed","items":list(ts)}
def accepted(a,e,defs):
    if e["kind"]=="sequence" and a["kind"] in SEQ:
        return a["item"]==e["item"]
    return assignable(a,e,defs)
def joined(a,b,defs):
    alts=[]
    for t in alternatives(a,defs)+alternatives(b,defs):
        if t not in alts: alts.append(t)
    return alts[0] if len(alts)==1 else {"kind":"union","items":alts}
def params_of(f): return [p["type"] for p in f["parameters"]]

def hashable_type(t,defs,seen=()):
    """Conservative Python hashability proof, not a generic structural encoding."""
    k=t["kind"]
    if k in {"int","bool","str","none"}: return True
    if k in {"tuple","frozenset"}: return hashable_type(t["item"],defs,seen)
    if k=="tuple-fixed": return all(hashable_type(x,defs,seen) for x in t["items"])
    if k=="ref":
        q=t["name"]
        if q in seen or q not in defs: return False
        d=defs[q]
        if d["kind"]=="enum": return True
        if d["kind"]=="record" and not d["deferred_methods"]:
            return all(hashable_type(f["type"],defs,(*seen,q)) for f in d["fields"])
    # Mutable list/set/map, ambiguous union equality, generic sequences and
    # dynamic/unknown hashes are never admitted by the structural IR operator.
    return False

class RichBody(LowerBody):
    def __init__(self,mod,fn,tree,defs):
        self.signatures={}; self.proofs={}; self.origins={}; self.field_limits={}
        super().__init__(mod,fn,tree,defs)
        whole_locals={name for st in fn.body for name in bound_vars(st)}|set(self.locals)
        need(not whole_locals&set(self.binding),"whole-function local/global shadowing not admitted")
    def annotation(self,n):
        if isinstance(n,ast.Constant) and n.value is None: return NONE
        if isinstance(n,ast.Subscript):
            name=self.global_target(n.value)
            kind=name if name else (n.value.id if isinstance(n.value,ast.Name) and n.value.id not in self.binding and n.value.id not in self.locals else None)
            if kind in ("collections.abc.Sequence","frozenset","list"):
                return item({"collections.abc.Sequence":"sequence"}.get(kind,kind),self.annotation(n.slice))
            if kind=="tuple":
                parts=n.slice.elts if isinstance(n.slice,ast.Tuple) else [n.slice]
                if len(parts)==2 and isinstance(parts[1],ast.Constant) and parts[1].value is Ellipsis:
                    return item("tuple",self.annotation(parts[0]))
                return fixed(*(self.annotation(x) for x in parts))
            if kind=="collections.abc.Mapping" and isinstance(n.slice,ast.Tuple) and len(n.slice.elts)==2:
                return {"kind":"mapping","key":self.annotation(n.slice.elts[0]),"value":self.annotation(n.slice.elts[1])}
            raise LoweringRefusal("unknown generic type shape")
        return super().annotation(n)
    def intrinsic(self,n,name):
        return isinstance(n,ast.Name) and n.id==name and name not in self.locals and name not in self.binding
    def conditional(self,n):
        if isinstance(n,ast.BoolOp):
            return self.make(n,"and" if isinstance(n.op,ast.And) else "or",B,values=[self.conditional(x) for x in n.values])
        x=self.expression(n); t=x["type"]
        if t==B: return x
        need(t["kind"] in COL or t in (I,T,NONE),"unproved truth protocol")
        return self.make(n,"truth",B,value=x)
    def origin(self,x):
        if x["op"]=="arg" and x["name"] in self.origins: return self.origins[x["name"]]
        return x
    def upper(self,x):
        x=self.origin(x)
        if "max_count" in x: return x["max_count"]
        if x["op"]=="field": return self.field_limits.get((x["record"],x["index"]),(32,32))[0]
        if x["op"]=="fixed-tuple": return len(x["parts"])
        return 32
    def split_bound(self,parts):
        # A filtered identity selection from source and its stable complement
        # can jointly contain at most len(source), even with repeated values.
        # Compare sources ignoring spans, *not* distinct records by identity.
        def base(x):
            return x["name"] if x.get("op")=="arg" else None
        for a,b in (parts,parts[::-1]):
            if a.get("op")!="collect" or b.get("op")!="collect" or a["mode"]!="list" or b["mode"]!="list": continue
            if (not base(a["iterable"]) or base(a["iterable"])!=base(b["iterable"]) or
                base(a["element"])!=a["binder"] or base(b["element"])!=b["binder"] or len(b["filters"])!=1): continue
            f=b["filters"][0]
            if (f["op"]=="membership" and f["negate"] and base(f["left"])==b["binder"] and self.origin(f["right"]) is a):
                return self.upper(a["iterable"])
        return None
    def comp(self,n,mode):
        need(len(n.generators)==1,"nested comprehension needs work proof")
        g=n.generators[0]; need(isinstance(g.target,ast.Name) and not g.is_async,"unknown binder")
        need(g.target.id not in self.locals,"comprehension shadowing invalidates dominating proofs")
        it=self.expression(g.iter)
        need(it["type"]["kind"] in SEQ,"only ordered finite iterables")
        old=self.locals; old_origins=self.origins; self.origins={k:v for k,v in old_origins.items() if k!=g.target.id}; self.locals={**old,g.target.id:it["type"]["item"]}
        try: predicates=[self.conditional(x) for x in g.ifs]; result=self.conditional(n.elt) if mode=="any" else self.expression(n.elt)
        finally: self.locals=old; self.origins=old_origins
        if mode=="set": need(hashable_type(result["type"],self.defs),"unproved Python set-element hashability")
        t=B if mode=="any" else item(mode,result["type"])
        return self.make(n,"collect",t,mode=mode,iterable=it,binder=g.target.id,filters=predicates,element=result,max_count=self.upper(it))
    def expression(self,n):
        if isinstance(n,ast.Constant) and n.value is None:
            return self.make(n,"literal",NONE,value=None)
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.Not):
            return self.make(n,"not",B,value=self.conditional(n.operand))
        if isinstance(n,(ast.SetComp,ast.ListComp)):
            return self.comp(n,"set" if isinstance(n,ast.SetComp) else "list")
        if isinstance(n,ast.Subscript):
            v=self.expression(n.value); ix=self.expression(n.slice)
            need(v["type"]["kind"] in SEQ and ix["type"]==I,"unproved index types")
            lo=self.proofs.get(ast.dump(n.value),0)
            need(ix["op"]=="literal" and 0<=ix["value"]<lo,"missing dominating length proof for index")
            return self.make(n,"checked-index",v["type"]["item"],seq=v,index=ix,proven_min_length=lo)
        if isinstance(n,ast.IfExp):
            cond=self.conditional(n.test); a=self.expression(n.body); b=self.expression(n.orelse)
            return self.make(n,"choose",joined(a["type"],b["type"],self.defs),condition=cond,then=a,otherwise=b)
        if isinstance(n,ast.Tuple):
            if any(isinstance(v,ast.Starred) for v in n.elts):
                need(all(isinstance(v,ast.Starred) for v in n.elts),"only homogeneous spreads")
                xs=[self.expression(v.value) for v in n.elts]
                need(all(e["type"]["kind"] in SEQ for e in xs),"unproved spread iterable")
                t=xs[0]["type"]["item"]
                need(all(e["type"]["item"]==t for e in xs),"mixed spread element types")
                normal=sum(self.upper(x) for x in xs)
                paired=self.split_bound([self.origin(x) for x in xs]) if len(xs)==2 else None
                bound=min(normal,paired) if paired is not None else normal
                need(bound<=32,"no bounded concat/subset partition proof")
                return self.make(n,"concat-tuples",item("tuple",t),parts=xs,max_count=bound,
                                 proof="stable-subset-plus-complement" if paired is not None else "sum-of-input-maxima")
            xs=[self.expression(v) for v in n.elts]
            return self.make(n,"fixed-tuple",fixed(*[x["type"] for x in xs]),parts=xs)
        if isinstance(n,ast.BinOp) and isinstance(n.op,(ast.BitAnd,ast.BitOr,ast.Sub)):
            l=self.expression(n.left); r=self.expression(n.right); lt,rt=l["type"],r["type"]
            if lt["kind"] in SETS or rt["kind"] in SETS:
                need(lt["kind"] in SETS and rt["kind"] in SETS and lt["item"]==rt["item"],"same-typed sets required")
                bound=(self.upper(l)+self.upper(r) if isinstance(n.op,ast.BitOr)
                       else self.upper(l) if isinstance(n.op,ast.Sub) else min(self.upper(l),self.upper(r)))
                need(bound<=32,"unproved union output bound")
                return self.make(n,"set-op",lt,max_count=bound,operator={ast.BitAnd:"intersect",ast.BitOr:"union",ast.Sub:"difference"}[type(n.op)],left=l,right=r)
            if isinstance(n.op,ast.Sub): return self.int_op(n,"subtract",l,r)
            raise LoweringRefusal("unsupported non-set bit operation")
        if isinstance(n,ast.Compare) and len(n.ops)==1:
            op=n.ops[0]
            if isinstance(op,(ast.In,ast.NotIn)):
                l=self.expression(n.left); r=self.expression(n.comparators[0])
                need(r["type"]["kind"] in SEQ|SETS and l["type"]==r["type"]["item"],"typed membership requires equal element type")
                return self.make(n,"membership",B,negate=isinstance(op,ast.NotIn),left=l,right=r)
            if isinstance(op,(ast.Is,ast.IsNot)) and isinstance(n.comparators[0],ast.Constant) and n.comparators[0].value is None:
                l=self.expression(n.left)
                need(NONE in alternatives(l["type"],self.defs),"None outside identity domain")
                return self.make(n,"is-none",B,negate=isinstance(op,ast.IsNot),value=l)
        return super().expression(n)
    def call(self,n):
        f=n.func; q=self.global_target(f)
        if q in self.signatures:
            ps,result=self.signatures[q]
            need(len(ps)==len(n.args) and not n.keywords,"local call requires exact positional arguments")
            xs=[self.expression(x) for x in n.args]
            need(all(accepted(e["type"],p["type"],self.defs) for e,p in zip(xs,ps)),"local call argument mismatch")
            return self.make(n,"invoke",result,callee=q,args=xs)
        if self.intrinsic(f,"len"):
            need(len(n.args)==1 and not n.keywords,"len arity")
            x=self.expression(n.args[0]); need(x["type"]["kind"] in COL,"unknown length dispatch")
            return self.make(n,"length",I,(0,32),value=x)
        if self.intrinsic(f,"tuple") or self.intrinsic(f,"any"):
            need(len(n.args)==1 and not n.keywords,"tuple/any arity")
            if isinstance(n.args[0],ast.GeneratorExp): return self.comp(n.args[0],f.id)
            need(f.id=="tuple","any requires directly consumed generator")
            x=self.expression(n.args[0])
            need(x["type"]["kind"] in SEQ,"tuple requires ordered sequence")
            return self.make(n,"to-tuple",item("tuple",x["type"]["item"]),value=x,max_count=self.upper(x))
        if isinstance(f,ast.Attribute) and f.attr=="get":
            need(len(n.args)==2 and not n.keywords,"map.get(key,default)")
            m=self.expression(f.value); t=m["type"]; need(t["kind"]=="mapping","unproved receiver")
            ix=self.expression(n.args[0]); need(ix["type"]==t["key"],"map key type")
            d=n.args[1]
            if isinstance(d,ast.Call) and self.intrinsic(d.func,"frozenset") and not(d.args or d.keywords):
                need(t["value"]["kind"]=="frozenset","empty set default type")
                default=self.make(d,"empty-set",t["value"],max_count=0)
            else: default=self.expression(d)
            need(default["type"]==t["value"],"map default type")
            value_cap=self.field_limits.get((m.get("record"),m.get("index")),(32,32))[1]
            return self.make(n,"map-get",t["value"],mapping=m,index=ix,default=default,max_count=max(value_cap,self.upper(default)))
        return super().call(n)
    def scope(self,new,fn,implications=None):
        old=self.locals; proofs=self.proofs; origins=self.origins
        self.locals={**old,**new}; self.proofs={**proofs,**(implications or {})}
        self.origins={k:v for k,v in origins.items() if k not in new}
        try: return fn()
        finally: self.locals=old; self.proofs=proofs; self.origins=origins
    def statements(self,body):
        out=[]; terminal=False
        for st in body:
            need(not terminal,"unreachable statement is not ignored")
            if isinstance(st,ast.If):
                cond=self.conditional(st.test); then={}; other={}
                t=st.test
                if isinstance(t,ast.Compare) and isinstance(t.left,ast.Name) and len(t.ops)==1 and isinstance(t.ops[0],(ast.Is,ast.IsNot)) and isinstance(t.comparators[0],ast.Constant) and t.comparators[0].value is None:
                    name=t.left.id; others=[x for x in alternatives(self.locals[name],self.defs) if x!=NONE]
                    need(len(others)==1,"only one non-None alternative for narrowing")
                    then,other=({name:NONE},{name:others[0]}) if isinstance(t.ops[0],ast.Is) else ({name:others[0]},{name:NONE})
                guards={}
                if (isinstance(t,ast.Compare) and len(t.ops)==len(t.comparators)==1 and isinstance(t.left,ast.Call)
                    and self.intrinsic(t.left.func,"len") and len(t.left.args)==1 and not t.left.keywords
                    and isinstance(t.ops[0],(ast.Eq,ast.Gt,ast.GtE)) and not any(isinstance(v,ast.Call) for v in ast.walk(t.left.args[0]))
                    and isinstance(t.comparators[0],ast.Constant) and type(t.comparators[0].value) is int):
                    guards[ast.dump(t.left.args[0])]=t.comparators[0].value+int(isinstance(t.ops[0],ast.Gt))
                l,lt=self.scope(then,lambda:self.statements(st.body),guards); r,rt=self.scope(other,lambda:self.statements(st.orelse))
                out.append({"op":"if","condition":cond,"then":l,"otherwise":r,"span":span(st)})
                terminal=lt and rt
            elif isinstance(st,ast.Assign):
                need(len(st.targets)==1,"single local assignment required")
                x=self.expression(st.value); tar=st.targets[0]
                if isinstance(tar,ast.Name): ns=[tar.id]; ts=[x["type"]]; unpack=False
                else:
                    need(isinstance(tar,ast.Tuple) and all(isinstance(a,ast.Name) for a in tar.elts),"tuple assignment needs names")
                    need(x["type"]["kind"]=="tuple-fixed" and len(tar.elts)==len(x["type"]["items"]),"tuple assignment arity")
                    ns=[a.id for a in tar.elts]; ts=x["type"]["items"]; unpack=True
                need(len(set(ns))==len(ns) and all(a not in self.locals for a in ns),"reassignment not admitted in SSA profile")
                self.locals.update(zip(ns,ts))
                if not unpack: self.origins[ns[0]]=x
                out.append({"op":"bind","names":ns,"unpack":unpack,"value":x,"span":span(st)})
            elif isinstance(st,ast.For):
                need(isinstance(st.target,ast.Name) and not st.orelse and st.target.id not in self.locals,"unproved for binding")
                it=self.expression(st.iter); need(it["type"]["kind"] in SEQ,"only bounded ordered for iterable")
                inner,_=self.scope({st.target.id:it["type"]["item"]},lambda:self.statements(st.body))
                out.append({"op":"ordered-for","binder":st.target.id,"iterable":it,"body":inner,"span":span(st)})
            else:
                piece,terminal=super().statements([st]);out.extend(piece)
        return out,terminal

def rich_program(modules,layout,flow,*,collection_bounds=None):
    from lowering import check_bundle
    try:
        check_bundle(modules,layout,flow)
        need(all(len(g)==1 for g in flow["components"]),"recursive typed lowering")
        defs=layout["definitions"]; ordered={}; bodies={}
        trees={mod:ast.parse(src,filename=mod) for mod,src in modules.items()}
        for q in flow["reachable"]:
            mod,name=q.rsplit(".",1)
            fs=[n for n in trees[mod].body if isinstance(n,ast.FunctionDef) and n.name==name]
            need(len(fs)==1,"unresolved ordinary body")
            bodies[q]=RichBody(mod,fs[0],trees[mod],defs)
        def cap(rule):
            return rule.count[1] if rule and rule.count else 32
        limits={}
        for (record,name),rule in (collection_bounds or {}).items():
            if record not in defs: continue
            fs=defs[record]["fields"]; matches=[i for i,f in enumerate(fs) if f["name"]==name]
            need(len(matches)==1,"unknown field bound")
            a,b=cap(rule),cap(rule.inner); need(type(a) is int and type(b) is int and 0<=a<=32 and 0<=b<=32,"invalid bound")
            if (a,b)!=(32,32): limits[record,matches[0]]=(a,b)
        signatures={q:(b.params,b.result) for q,b in bodies.items()}
        for (q,) in flow["components"]:
            b=bodies[q]; b.signatures=signatures; b.field_limits=limits
            ordered[q]={"source_sha256":sha(modules[b.module]),**b.lower()}
        return {"format":"typed-static-rich-ir-v1","length_limits":[[q,defs[q]["fields"][i]["name"],a,b] for (q,i),(a,b) in sorted(limits.items())],"functions":ordered,"roots":flow["roots"],"definitions":defs,
                "flow_sha256":sha(json.dumps(flow,sort_keys=True,separators=(",",":")).encode()),
                "layout_sha256":sha(json.dumps(layout,sort_keys=True,separators=(",",":")).encode()),
                "source_executed":False,"blood_executed":False}
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError) as e:
        raise RichRefusal("typed plan refused: "+str(e)) from e

class RichVM(Interpreter):
    def __init__(self,env,program):
        super().__init__(env); self.program=program
    def in_env(self,env,fn):
        old=self.env; self.env=env
        try: return fn()
        finally: self.env=old
    def value(self,e):
        op=e["op"]
        if op not in {"truth","collect","checked-index","choose","concat-tuples","fixed-tuple","set-op","membership","is-none","invoke","length","to-tuple","map-get","empty-set"}: return super().value(e)
        self.step()
        if op=="truth": ans=truth(self.value(e["value"]))
        elif op=="length": ans=len(values(self.value(e["value"]),("t","l","s","m")))
        elif op=="empty-set": ans=["s"]
        elif op=="map-get":
            # Evaluation order matters even on a hit: receiver, key, then default.
            m=self.value(e["mapping"]); k=self.value(e["index"]); d=self.value(e["default"]); ans=lookup(m,k,d)
        elif op=="to-tuple": ans=["t",*values(self.value(e["value"]))]
        elif op=="fixed-tuple": ans=["t",*[self.value(x) for x in e["parts"]]]
        elif op=="concat-tuples":
            xs=[]
            for x in e["parts"]: xs.extend(values(self.value(x)))
            need(len(xs)<=32,"bounded spread result exceeded"); ans=["t",*xs]
        elif op=="checked-index": ans=index(self.value(e["seq"]),self.value(e["index"]))
        elif op=="choose": ans=self.value(e["then"] if self.value(e["condition"]) else e["otherwise"])
        elif op=="set-op": ans=setop(e["operator"],self.value(e["left"]),self.value(e["right"]))
        elif op=="membership":
            wanted=key(self.value(e["left"])); xs=values(self.value(e["right"]),("l","t","s"))
            found=False
            for x in xs:
                self.step()
                if key(x)==wanted: found=True; break
            ans=not found if e["negate"] else found
        elif op=="is-none": ans=(self.value(e["value"]) is None)!=e["negate"]
        elif op=="invoke":
            f=self.program["functions"][e["callee"]]
            args=[self.value(x) for x in e["args"]]
            env=dict(zip((p["name"] for p in f["parameters"]),args))
            did,ans=self.in_env(env,lambda:self.body(f["body"])); need(did,"callee did not return")
        elif op=="collect":
            xs=values(self.value(e["iterable"])); acc=[]; matched=False
            for x in xs:
                self.step()
                def one():
                    if not all(self.value(p) for p in e["filters"]): return False,None
                    return True,self.value(e["element"])
                take,v=self.in_env({**self.env,e["binder"]:x},one)
                if take:
                    if e["mode"]=="any":
                        if v: matched=True; break
                    else: acc.append(v)
            ans=(matched if e["mode"]=="any" else make_set(acc) if e["mode"]=="set"
                 else ["l" if e["mode"]=="list" else "t",*acc])
        if e["type"]==I: need(type(ans) is int and e["interval"][0]<=ans<=e["interval"][1],"integer proof violated")
        return ans
    def body(self,statements):
        for st in statements:
            if st["op"]=="bind":
                self.step(); v=self.value(st["value"]); ts=values(v,("t",)) if st["unpack"] else [v]
                need(len(ts)==len(st["names"]),"bind arity mismatch"); self.env.update(zip(st["names"],ts))
            elif st["op"]=="ordered-for":
                self.step()
                for x in values(self.value(st["iterable"])):
                    self.step()
                    did,v=self.in_env({**self.env,st["binder"]:x},lambda:self.body(st["body"]))
                    if did: return True,v
            else:
                did,v=super().body([st])
                if did: return True,v
        return False,None

def prepare(program, root):
    """Compile reusable boundary codecs, not runtime state. One fresh VM per invocation.

    Only for locally produced/trusted IR. The caller must enforce full domain
    invariants (including reviewed constructors); no source process is started.
    """
    try:
        need(program["format"]=="typed-static-rich-ir-v1" and root in program["roots"],"unadmitted root")
        f=program["functions"][root]; defs=program["definitions"]
        lim={(q,name):Rule(count=(0,a),inner=Rule(count=(0,b))) for q,name,a,b in program["length_limits"]}
        c=Codec(defs,fixed(*params_of(f)),bounds=lim); out=Codec(defs,f["return"],bounds=lim)
    except (LoweringRefusal,TransportRefusal,TypeError,KeyError,IndexError) as e:
        raise RichRefusal("typed domain refused: "+str(e)) from e
    def observe(args):
        try:
            typed=c.decode(c.encode(args)); env=dict(zip((p["name"] for p in f["parameters"]),typed[1:]))
            did,v=RichVM(env,program).body(f["body"]); need(did,"missing return")
            return out.decode(out.encode(v))
        except (LoweringRefusal,TransportRefusal,TypeError,KeyError,IndexError) as e:
            raise RichRefusal("typed observation refused: "+str(e)) from e
    return observe

def rich_interpret(program, root, args):
    return prepare(program,root)(args)
