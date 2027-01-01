"""Static body-planning evidence, never runtime/translation certification.

Input is already-authorized source bytes keyed by importable module identity. No
filesystem, import, eval, subprocess, package loader or network access in plan().
A fact is an operation in a lexical execution *region*, never an executed trace.
"""
import ast
import hashlib
import re
from collections import defaultdict

EXPORTS = {"collections.abc":{"Mapping","Sequence"}, "dataclasses":{"dataclass"}, "enum":{"Enum"}, "re":{"Pattern"}}
STD = set(EXPORTS)
MAX_MODULES=256
MAX_MODULE_BYTES=262144
MAX_PROJECT_BYTES=4194304
MAX_NODES=131072
MAX_DEPTH=64

class FlowResourceLimit(ValueError):
    """Stop the complete plan rather than emit truncated evidence."""

def structural_size(tree, left):
    todo=[(tree,0)]; n=0
    while todo:
        node, depth=todo.pop(); n+=1
        if n>left or depth>MAX_DEPTH:
            raise FlowResourceLimit("static flow profile exceeds AST node or depth budget")
        todo.extend((c,depth+1) for c in ast.iter_child_nodes(node))
    return n
BUILT = {"len":"length", "tuple":"tuple-consume", "frozenset":"set-freeze",
         "any":"any-short-circuit", "min":"min", "max":"max"}
BIN = {ast.Add:"add",ast.Sub:"subtract",ast.FloorDiv:"floor-divide",
       ast.BitAnd:"bit-and",ast.BitOr:"bit-or"}
CMP = {ast.Eq:"equal",ast.NotEq:"not-equal",ast.In:"member",ast.NotIn:"not-member",
       ast.Is:"identity",ast.IsNot:"not-identical",ast.Lt:"less",ast.LtE:"at-most",
       ast.Gt:"greater",ast.GtE:"at-least"}
R = {"not-member": ["full-structural-equality"], "member":["full-structural-equality"],
     "floor-divide":["nonzero-divisor","source-floor-semantics"],
     "mapping-get-eager-default":["canonical-immutable-map","left-to-right-arguments"],
     "record-field":["declared-field-no-descriptor"], "for-in-order":["bounded-input","ordered-iteration"],
     "generator-deferred":["bounded-input","evaluation-order"], "any-short-circuit":["boolean-truth","early-exit"],
     "subscript":["in-range-or-same-error"], "bit-and":["operand-types"], "subtract":["operand-types"],
     "bit-or":["operand-types"], "tuple-spread":["bounded-result"], "record-construct":["validated-schema"],
     "pattern-type":["closed-tag","no-custom-instance-check"]}

def span(n):
    return [n.lineno,n.col_offset,n.end_lineno,n.end_col_offset] if hasattr(n,"lineno") else None

def mark(code, owner, n, detail):
    return {"code":code,"owner":owner,"span":span(n),"detail":detail}

def dots(n):
    if isinstance(n,ast.Name): return n.id
    if isinstance(n,ast.Attribute):
        base=dots(n.value)
        return base+"."+n.attr if base else None
    return None

def union_names(n):
    return isinstance(n,ast.Name) or (isinstance(n,ast.BinOp) and isinstance(n.op,ast.BitOr)
                                      and union_names(n.left) and union_names(n.right))

def annshape(n):
    """Inventory grammar, not a proof an annotation is safe to evaluate."""
    return n is None or all(isinstance(x,(ast.Name,ast.Attribute,ast.Subscript,ast.Load,ast.BinOp,
                                         ast.BitOr,ast.Constant,ast.Tuple)) for x in ast.walk(n))

class Index:
    def __init__(self, modules):
        self.bind={}; self.functions={}; self.classes={}; self.issues=defaultdict(list)
        self.imported=[]; self.decls=[]; self.files=[]; self.record=set(); self.modules=set(modules); self.imports=defaultdict(set)
        if (len(modules)>MAX_MODULES or any(len(b)>MAX_MODULE_BYTES for b in modules.values())
            or sum(map(len,modules.values()))>MAX_PROJECT_BYTES):
            raise FlowResourceLimit("static flow profile exceeds module count or source byte budget")
        nodes_left=MAX_NODES
        for mod,raw in sorted(modules.items()):
            self.files.append({"module":mod,"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()})
            try:
                tree=ast.parse(raw.decode("utf-8"), filename=mod)
            except (UnicodeError,SyntaxError,ValueError,RecursionError) as e:
                self.issues[mod].append(mark("invalid-source",mod,None,type(e).__name__)); continue
            nodes_left-=structural_size(tree,nodes_left)
            for n in tree.body: self.top(mod,n)
        for mod,ns,key,n in self.imported:
            if ns in self.modules and (ns,key) not in self.bind or ns in STD and key not in EXPORTS[ns]:
                self.issues[mod].append(mark("unresolved-import",mod,n,ns+"."+key))
        for mod in sorted(self.modules):
            parts=mod.split(".")
            for i in range(1,len(parts)):
                pkg=".".join(parts[:i])
                if pkg not in self.modules: self.issues[mod].append(mark("missing-package-initializer",mod,None,pkg))
        for q,n in self.classes.items():
            m=q.rsplit(".",1)[0]
            is_record=(not n.bases and not n.keywords and len(n.decorator_list)==1
                       and self.frozen(m,n.decorator_list[0]))
            if is_record and all(not isinstance(st,(ast.FunctionDef,ast.AsyncFunctionDef)) or st.name=="__post_init__" for st in n.body):
                self.record.add(q)
            if (n.keywords or any(self.qualified(m,base)!="enum.Enum" and not (isinstance(base,ast.Name) and base.id=="ValueError" and (m,base.id) not in self.bind) for base in n.bases)
                or any(not self.frozen(m,d) for d in n.decorator_list)):
                self.issues[m].append(mark("module-definition-evaluation",m,n,"unverified class base, metaclass or decorator"))
            for st in n.body:
                allowed=(isinstance(st,(ast.FunctionDef,ast.AsyncFunctionDef,ast.Pass))
                    or isinstance(st,ast.Expr) and isinstance(st.value,ast.Constant) and isinstance(st.value.value,str)
                    or isinstance(st,ast.AnnAssign) and isinstance(st.target,ast.Name) and annshape(st.annotation) and (st.value is None or isinstance(st.value,ast.Constant))
                    or isinstance(st,ast.Assign) and all(isinstance(t,ast.Name) for t in st.targets) and isinstance(st.value,ast.Constant))
                if not allowed: self.issues[m].append(mark("module-definition-evaluation",m,st,"unverified class-body operation"))
        for q,(m,fn) in self.functions.items():
            args=fn.args
            params=args.posonlyargs+args.args+args.kwonlyargs+[a for a in [args.vararg,args.kwarg] if a]
            if (fn.decorator_list or any(not isinstance(d,ast.Constant) for d in args.defaults+list(filter(None,args.kw_defaults)))
                or any(not annshape(an) for an in [fn.returns]+[a.annotation for a in params])):
                self.issues[m].append(mark("module-definition-evaluation",m,fn,q))
    def frozen(self,mod,node):
        return (isinstance(node,ast.Call) and self.qualified(mod,node.func)=="dataclasses.dataclass"
                and not node.args and len(node.keywords)==1 and node.keywords[0].arg=="frozen"
                and isinstance(node.keywords[0].value,ast.Constant) and node.keywords[0].value.value is True)
    def binding(self,mod,key,value,n):
        if (mod,key) in self.bind:
            self.issues[mod].append(mark("ambiguous-binding",mod,n,key))
        self.bind[mod,key]=value
    def top(self,mod,n):
        p=mod+"."
        if isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str): return
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            for a in n.names:
                ns=(n.module or "") if isinstance(n,ast.ImportFrom) else a.name
                if a.name=="*" or getattr(n,"level",0) or not ns:
                    self.issues[mod].append(mark("unsupported-import",mod,n,ns)); continue
                self.imports[mod].add(ns)
                if isinstance(n,ast.ImportFrom): self.imported.append((mod,ns,a.name,n))
                if ns in STD and any(dep==ns.split(".")[0] or dep==ns for dep in self.modules):
                    self.issues[mod].append(mark("shadowed-stdlib",mod,n,ns))
                if ns not in self.modules|STD:
                    self.issues[mod].append(mark("unverified-import",mod,n,ns))
                val=ns+"."+a.name if isinstance(n,ast.ImportFrom) else (a.name if a.asname else a.name.split(".")[0])
                self.binding(mod,a.asname or a.name.split(".")[0],val,n)
            return
        if isinstance(n,(ast.FunctionDef,ast.ClassDef,ast.AsyncFunctionDef)):
            q=p+n.name; self.binding(mod,n.name,q,n)
            self.decls.append({"name":q,"kind":type(n).__name__,"span":span(n)})
            if isinstance(n,ast.ClassDef):
                self.classes[q]=n
                for m in n.body:
                    if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef)):
                        name=q+"."+m.name; self.functions[name]=(mod,m)
                        self.decls.append({"name":name,"kind":"Method","span":span(m)})
            else: self.functions[q]=(mod,n)
        elif isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name):
            name=n.targets[0].id
            if union_names(n.value):
                for ref in ast.walk(n.value):
                    if (isinstance(ref,ast.Name) and (mod,ref.id) not in self.bind
                        and ref.id not in {"bool","int","str","tuple","list","frozenset"}):
                        self.issues[mod].append(mark("unresolved-alias",mod,ref,ref.id))
            self.binding(mod,name,p+name,n)
            self.decls.append({"name":p+name,"kind":"Binding","span":span(n)})
            if not union_names(n.value): self.issues[mod].append(mark("module-executable",mod,n,"non-type binding"))
        else: self.issues[mod].append(mark("module-executable",mod,n,type(n).__name__))
    def qualified(self,mod,n):
        name=dots(n)
        if not name: return None
        first,_,tail=name.partition("."); val=self.bind.get((mod,first))
        return val+("."+tail if tail else "") if val else None

def local_names(n):
    if isinstance(n,ast.Name): return {n.id}
    if isinstance(n,(ast.List,ast.Tuple)):
        return {key for child in n.elts for key in local_names(child)}
    return set()

def bound_vars(n):
    """Python decides function locals for the whole body; comprehensions bind separately."""
    if isinstance(n,(ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp,ast.Lambda)): return set()
    if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): return {n.name}
    if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store): return {n.id}
    return {key for child in ast.iter_child_nodes(n) for key in bound_vars(child)}

class Body:
    def __init__(self,ix,mod,owner,fn):
        self.ix=ix; self.mod=mod; self.owner=owner; self.facts=[]; self.errors=[]; self.calls=set()
        self.region=[]; self.extra=[]; self.schemas=set()
        args=fn.args; params=args.posonlyargs+args.args+args.kwonlyargs+[a for a in [args.vararg,args.kwarg] if a]
        self.locals={a.arg for a in params}|{key for st in fn.body for key in bound_vars(st)}
        self.ann={a.arg:a.annotation for a in params}
        self.ambiguous={key for st in fn.body for key in bound_vars(st)}
        if isinstance(fn,ast.AsyncFunctionDef): self.bad("async-function",fn,fn.name)
        if fn.decorator_list: self.bad("decorated-function",fn,fn.name)
        if args.defaults or any(x is not None for x in args.kw_defaults):
            self.bad("signature-evaluation",fn,"default values outside body profile")
        if not all(annshape(x) for x in [fn.returns]+list(self.ann.values())): self.bad("signature-evaluation",fn,"dynamic annotation")
        if args.vararg or args.kwarg: self.bad("dynamic-signature",fn,"variadic parameters")
        for an in [fn.returns]+list(self.ann.values()):
            if an:
                for a in ast.walk(an):
                    if isinstance(a,ast.Name):
                        name=ix.qualified(mod,a)
                        if name: self.schemas.add(name)
        for stmt in fn.body: self.statement(stmt)
    def bad(self,c,n,d): self.errors.append(mark(c,self.owner,n,d))
    def fact(self,op,n,target=None):
        self.facts.append({"owner":self.owner,"op":op,"span":span(n),"region":list(self.region),
                           "target":target,"requires":R.get(op,[])})
    def local(self,key): return key in self.locals or any(key in scope for scope in self.extra)
    def enter(self,n,branch,fn):
        self.region.append(f"{n.lineno}:{n.col_offset}/{branch}")
        try: fn()
        finally: self.region.pop()
    def target(self,n):
        s=dots(n)
        return self.ix.qualified(self.mod,n) if s and not self.local(s.split(".")[0]) else None
    def mapping(self,n):
        # Only direct typed arguments or their unmodified, declared fields.
        def base(mod,an):
            if an is None: return None
            return self.ix.qualified(mod,an.value if isinstance(an,ast.Subscript) else an)
        if isinstance(n,ast.Name) and n.id not in self.ambiguous and not any(n.id in s for s in self.extra):
            return n.id if base(self.mod,self.ann.get(n.id))=="collections.abc.Mapping" else None
        if not isinstance(n,ast.Attribute) or not isinstance(n.value,ast.Name): return None
        x=n.value.id
        if x in self.ambiguous or any(x in s for s in self.extra): return None
        q=base(self.mod,self.ann.get(x)); cls=self.ix.classes.get(q)
        if not cls: return None
        mod=q.rsplit(".",1)[0]
        fields=[st for st in cls.body if isinstance(st,ast.AnnAssign) and isinstance(st.target,ast.Name) and st.target.id==n.attr]
        if len(fields)!=1 or base(mod,fields[0].annotation)!="collections.abc.Mapping": return None
        self.schemas.add(q); return q+"."+n.attr
    def statement(self,n):
        if isinstance(n,ast.Return):
            if n.value: self.expr(n.value)
            self.fact("return",n)
        elif isinstance(n,ast.Assign):
            self.expr(n.value)
            for t in n.targets:
                if isinstance(t,(ast.Name,ast.Tuple,ast.List)) and all(isinstance(x,(ast.Name,ast.Tuple,ast.List,ast.Store)) for x in ast.walk(t)):
                    self.fact("bind-local",t)
                else: self.bad("nonlocal-write",t,type(t).__name__)
        elif isinstance(n,ast.If):
            self.expr(n.test); self.fact("if",n)
            self.enter(n,"then",lambda:[self.statement(s) for s in n.body])
            self.enter(n,"else",lambda:[self.statement(s) for s in n.orelse])
        elif isinstance(n,ast.For):
            self.expr(n.iter); self.fact("for-in-order",n)
            if not isinstance(n.target,ast.Name) or n.orelse: self.bad("unsupported-loop-shape",n,"non-name target or for/else")
            self.enter(n,"per-element",lambda:[self.statement(s) for s in n.body])
        elif isinstance(n,ast.Match):
            self.expr(n.subject); self.fact("match-first",n)
            for i,c in enumerate(n.cases):
                def arm(c=c):
                    self.pattern(c.pattern)
                    if c.guard: self.expr(c.guard)
                    self.enter(c.pattern,"matched",lambda:[self.statement(s) for s in c.body])
                self.enter(n,f"arm-{i}",arm)
        elif isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str): pass
        else: self.bad("unsupported-statement",n,type(n).__name__)
    def pattern(self,n):
        if isinstance(n,ast.MatchClass) and not(n.patterns or n.kwd_attrs or n.kwd_patterns):
            q=self.target(n.cls)
            if q not in self.ix.classes: self.bad("unresolved-pattern",n,dots(n.cls))
            else:
                self.schemas.add(q)
                if q not in self.ix.record: self.bad("unproved-record",n,q)
            self.fact("pattern-type",n,q)
        elif isinstance(n,ast.MatchOr):
            self.fact("pattern-or",n)
            for p in n.patterns: self.pattern(p)
        elif isinstance(n,ast.MatchAs) and not(n.name or n.pattern): self.fact("pattern-wildcard",n)
        else: self.bad("unsupported-pattern",n,type(n).__name__)
    def expr(self,n,*,consume=False):
        if isinstance(n,ast.Constant):
            if type(n.value) not in (str,int,bool,type(None)): self.bad("unsupported-literal",n,type(n.value).__name__)
        elif isinstance(n,ast.Name):
            if not self.local(n.id):
                q=self.target(n)
                if q in self.ix.classes: self.schemas.add(q)
                else: self.bad("unproved-global-read",n,n.id)
        elif isinstance(n,ast.Call): self.call(n)
        elif isinstance(n,ast.Attribute):
            self.expr(n.value)
            if n.attr.startswith("_"): self.bad("unsupported-field",n,n.attr)
            self.fact("record-field",n,n.attr)
        elif isinstance(n,ast.Subscript):
            self.expr(n.value); self.expr(n.slice); self.fact("subscript",n)
        elif isinstance(n,ast.IfExp):
            self.expr(n.test); self.fact("if-expression",n)
            self.enter(n,"then",lambda:self.expr(n.body)); self.enter(n,"else",lambda:self.expr(n.orelse))
        elif isinstance(n,ast.BoolOp):
            label="short-circuit-and" if isinstance(n.op,ast.And) else "short-circuit-or"
            self.fact(label,n)
            for i,v in enumerate(n.values):
                if i: self.enter(n,f"conditional-{i}",lambda:self.expr(v))
                else: self.expr(v)
        elif isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.Not): self.expr(n.operand); self.fact("not",n)
        elif isinstance(n,ast.Compare):
            self.expr(n.left)
            for i,(op,c) in enumerate(zip(n.ops,n.comparators)):
                def part(op=op,c=c):
                    self.expr(c)
                    if type(op) in CMP: self.fact(CMP[type(op)],n)
                    else: self.bad("unsupported-comparison",n,type(op).__name__)
                if i: self.enter(n,f"if-earlier-comparisons-pass-{i}",part)
                else: part()
        elif isinstance(n,ast.BinOp) and type(n.op) in BIN:
            self.expr(n.left); self.expr(n.right); self.fact(BIN[type(n.op)],n)
        elif isinstance(n,(ast.Tuple,ast.List,ast.Set)):
            for v in n.elts:
                if isinstance(v,ast.Starred):
                    self.expr(v.value)
                    if not isinstance(n,ast.Tuple): self.bad("unsupported-spread",v,type(n).__name__)
                else: self.expr(v)
            self.fact("tuple-spread" if isinstance(n,ast.Tuple) and any(isinstance(v,ast.Starred) for v in n.elts)
                      else type(n).__name__.lower()+"-literal",n)
        elif isinstance(n,(ast.ListComp,ast.SetComp,ast.GeneratorExp)):
            if isinstance(n,ast.GeneratorExp) and not consume: self.bad("escaping-generator",n,"not a direct, known consumer")
            self.comp(n)
        else: self.bad("unsupported-expression",n,type(n).__name__)
    def comp(self,n):
        op={ast.ListComp:"list-comprehension",ast.SetComp:"set-comprehension",ast.GeneratorExp:"generator-deferred"}[type(n)]
        self.fact(op,n); self.extra.append(set())
        names=[g.target.id if isinstance(g.target,ast.Name) else None for g in n.generators]
        if len(set(names))!=len(names): self.bad("comprehension-rebinding",n,"rebound iteration variable")
        for i,g in enumerate(n.generators):
            reads=[r.id for pred in g.ifs for r in ast.walk(pred) if isinstance(r,ast.Name) and isinstance(r.ctx,ast.Load)]
            if set(reads)&set(names[i+1:]): self.bad("comprehension-forward-binding",n,"guard reads a later binder")
            # Preserve Python sub-scope even with reused or callable-looking local names.
            # A later binder may turn a familiar builtin into a callable supplied by a row.
            if i and any(x in BUILT for x in names[i:]):
                self.bad("comprehension-forward-binding",n,"later binder shadows an intrinsic")
            if i and set(x.id for x in ast.walk(g.iter) if isinstance(x,ast.Name) and isinstance(x.ctx,ast.Load))&set(names[i:]):
                self.bad("comprehension-forward-binding",n,"nested iterable reads a later binder")
        def walk(i):
            if i==len(n.generators): self.expr(n.elt); return
            g=n.generators[i]; self.expr(g.iter)
            if not isinstance(g.target,ast.Name) or g.is_async:
                self.bad("unsupported-comprehension",n,"non-name target or async"); return
            self.extra[-1].add(g.target.id)
            def condition(j):
                if j==len(g.ifs): walk(i+1); return
                self.expr(g.ifs[j])
                self.enter(n,f"filter-{i}-{j}-passed",lambda:condition(j+1))
            self.enter(n,f"iteration-{i}",lambda:condition(0))
        walk(0); self.extra.pop()
    def call(self,n):
        f=n.func; q=self.target(f); method=False; builtin=False
        if q in self.ix.functions:
            op="call-local"; self.calls.add(q)
            args=self.ix.functions[q][1].args; pos=args.posonlyargs+args.args
            named=[p.arg for p in pos+args.kwonlyargs]
            supplied=[p.arg for p in pos[:len(n.args)]]+[k.arg for k in n.keywords]
            required=set(named[:len(pos)-len(args.defaults)]+[p.arg for p,d in zip(args.kwonlyargs,args.kw_defaults) if d is None])
            if (len(n.args)>len(pos) or len(set(supplied))!=len(supplied) or not required<=set(supplied)<=set(named)
                or any(k.arg in {a.arg for a in args.posonlyargs} for k in n.keywords)):
                self.bad("invalid-local-arguments",n,q)
        elif q in self.ix.classes:
            op="record-construct"; self.schemas.add(q)
            if q not in self.ix.record: self.bad("unproved-record",n,q)
            hook=q+".__post_init__"
            if hook in self.ix.functions: self.calls.add(hook)
        elif isinstance(f,ast.Name) and not self.local(f.id) and not q and f.id in BUILT:
            op=BUILT[f.id]; q=f.id; builtin=True
        elif isinstance(f,ast.Attribute):
            self.expr(f.value); method=True; q=self.mapping(f.value) if f.attr=="get" else None
            if q is None: self.bad("unproved-method",f,dots(f) or f.attr)
            op="mapping-get-eager-default" if q else "opaque-call"
        else:
            code="dynamic-call" if not isinstance(f,ast.Name) or self.local(f.id) else "unresolved-call"
            self.bad(code,f,dots(f) or type(f).__name__); op="opaque-call"
        for a in n.args: self.expr(a,consume=builtin and q in {"tuple","frozenset","any"})
        for kw in n.keywords:
            if not kw.arg: self.bad("keyword-unpack",kw,"**")
            self.expr(kw.value)
        if method and q and (len(n.args)!=2 or n.keywords): self.bad("unsupported-call-shape",n,"map.get(key, default) required")
        if builtin and (n.keywords or len(n.args) not in {"len":{1},"tuple":{0,1},"frozenset":{0,1},"any":{1},"min":{2},"max":{2}}[q]):
            self.bad("unsupported-call-shape",n,q)
        self.fact(op,n,q)

def components(graph):
    """Dependency-first SCC list. Iterative DFS, no Python stack proportional to graph depth."""
    seen=set(); finish=[]
    def visit(v,g):
        seen.add(v); stack=[(v,iter(sorted(g[v])))]
        while stack:
            name,it=stack[-1]
            for w in it:
                if w not in seen:
                    seen.add(w); stack.append((w,iter(sorted(g[w])))); break
            else:
                finish.append(name); stack.pop()
    for v in sorted(graph):
        if v not in seen: visit(v,graph)
    rev={v:set() for v in graph}
    for v,links in graph.items():
        for w in links: rev[w].add(v)
    order=finish[::-1]; seen=set(); groups=[]
    for v in order:
        if v not in seen:
            finish=[]; visit(v,rev); groups.append(sorted(finish))
    return groups[::-1]

def plan(modules, roots):
    ix=Index(modules); wanted=sorted(set(roots)); todo=set(wanted)&ix.functions.keys(); reached=set()
    bodies={q:Body(ix,mod,q,node) for q,(mod,node) in sorted(ix.functions.items())}
    while todo:
        q=todo.pop()
        if q not in reached:
            reached.add(q); todo.update(bodies[q].calls-reached)
    graph={q:sorted(bodies[q].calls) for q in sorted(reached)}
    scc=components(graph)
    blocked=[mark("missing-root",q,None,"root function not declared") for q in wanted if q not in ix.functions]
    needed_modules={ix.functions[q][0] for q in reached}
    mods=list(needed_modules)
    while mods:
        m=mods.pop(); parts=m.split(".")
        for dep in ({'.'.join(parts[:i]) for i in range(1,len(parts))}|ix.imports[m])&ix.modules:
            if dep not in needed_modules: needed_modules.add(dep); mods.append(dep)
    excluded=[]
    for m in sorted(ix.issues):
        (blocked if m in needed_modules else excluded).extend(ix.issues[m])
    for q,b in bodies.items(): (blocked if q in reached else excluded).extend(b.errors)
    for group in scc:
        if len(group)>1 or group[0] in graph[group[0]]:
            blocked.append(mark("recursive-component",group[0],ix.functions[group[0]][1],",".join(group)))
    facts=[f for q in sorted(reached) for f in bodies[q].facts]
    line_starts={m:[0]+[v.end() for v in re.finditer(rb"\r\n|\r|\n",raw)] for m,raw in modules.items()}
    for f in facts:
        m=ix.functions[f["owner"]][0]; a,b,c,d=f["span"]
        lo,hi=line_starts[m][a-1]+b,line_starts[m][c-1]+d
        f["raw_span"]=[lo,hi]
        f["slice_sha256"]=hashlib.sha256(modules[m][lo:hi]).hexdigest()
    dependencies=sorted({s for q in reached for s in bodies[q].schemas})
    return {"schema":"python-static-body-plan/v1","executable":False,"files":ix.files,
            "roots":wanted,"reachable":sorted(reached),"edges":graph,"components":scc,
            "body_modules":sorted(needed_modules),"schema_dependencies":dependencies,
            "declarations":ix.decls,"excluded_functions":sorted(bodies.keys()-reached),
            "facts":facts,"blockers":blocked,"excluded_blockers":excluded,
            "unproven":["signature and shape admissibility","module import-time equivalence",
                        "nominal and Python protocol dispatch","branch and exceptional behavior parity",
                        "bounded work, numeric and collection range proofs","typed Blood lowering",
                        "independent original and generated executable behavior"]}
