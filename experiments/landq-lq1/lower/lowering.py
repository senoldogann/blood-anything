"""Experimental, fail-closed typed IR lowering. Captured code is AST data only.

Only a bounded closed subset is modeled. No function-name-specialized behavior,
source execution, module loading, user-defined dispatch or native claims.
Source schema/layout and body-plan producers are trusted authored analyses;
they are replayed to bind their data to the exact given AST input.
"""
from __future__ import annotations

import ast
import hashlib
import json

from extract import extract_schema
from flow_plan import plan
from codec import Codec, TransportRefusal

I = {"kind": "int"}
B = {"kind": "bool"}
T = {"kind": "str"}
I32 = (-2**31, 2**31 - 1)
I64 = (-2**63, 2**63 - 1)
MAX_BODY_NODES = 1024
MAX_WORK = 4096


class LoweringRefusal(ValueError):
    """The source or typed observation is outside the modeled subset."""


def need(ok, message):
    if not ok:
        raise LoweringRefusal(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def ref(name):
    return {"kind": "ref", "name": name}


def span(node):
    return [node.lineno, node.col_offset, node.end_lineno, node.end_col_offset]


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = dotted(node.value)
        return head + "." + node.attr if head else None
    return None


def alternatives(t, defs, seen=()):
    if t["kind"] == "ref":
        name = t["name"]
        need(name in defs and name not in seen, "Unresolved or recursive type")
        d = defs[name]
        if d["kind"] == "alias":
            return alternatives(d["target"], defs, (*seen, name))
        need(d["kind"] in {"record", "enum"}, "Unsupported nominal type")
        return [t]
    if t["kind"] == "union":
        return [a for item in t["items"] for a in alternatives(item, defs, seen)]
    return [t]


def assignable(actual, expected, defs):
    return all(a in alternatives(expected, defs) for a in alternatives(actual, defs))


def integer_bound(interval):
    need(type(interval) in (tuple,list) and len(interval)==2 and
         all(type(x) is int for x in interval) and I32[0]<=interval[0]<=interval[1]<=I32[1],
         "Invalid declared i32 domain")
    return tuple(interval)


def module_bindings(module, tree):
    """The graph and declaration analyzers already reject ambiguous eager bindings."""
    bind = {}
    def add(name, value):
        need(name not in bind, f"Ambiguous module binding: {module}.{name}")
        bind[name] = value
    for st in tree.body:
        if isinstance(st, ast.ImportFrom):
            need(st.level == 0 and st.module is not None, "Unsupported import resolution")
            for alias in st.names:
                need(alias.name != "*", "Star import")
                add(alias.asname or alias.name, st.module + "." + alias.name)
        elif isinstance(st, ast.Import):
            for alias in st.names:
                add(alias.asname or alias.name.split(".")[0], alias.name if alias.asname else alias.name.split(".")[0])
        elif isinstance(st, (ast.FunctionDef, ast.ClassDef)):
            add(st.name, module + "." + st.name)
        elif isinstance(st, ast.Assign):
            for target in st.targets:
                need(isinstance(target, ast.Name), "Unsupported module assignment")
                add(target.id, module + "." + target.id)
        elif isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and type(st.value.value) is str:
            pass
        else:
            raise LoweringRefusal("Unmodeled module declaration")
    return bind


class LowerBody:
    def __init__(self, module, node, tree, defs, *, param_bounds=None, field_bounds=None, output_bound=None):
        self.module = module
        self.node = node
        self.defs = defs
        self.binding = module_bindings(module, tree)
        self.locals = {}
        self.params = []
        self.param_intervals = {}
        self.field_bounds = {} if field_bounds is None else field_bounds
        param_bounds = {} if param_bounds is None else param_bounds
        args = node.args
        need(not (node.decorator_list or args.posonlyargs or args.kwonlyargs or
                  args.vararg or args.kwarg or args.defaults), "Unsupported function signature")
        need(sum(1 for _ in ast.walk(node)) <= MAX_BODY_NODES, "Body syntax budget exceeded")
        need(all(type(i) is int and 0<=i<len(args.args) for i in param_bounds), "Unknown bounded argument position")
        for idx,arg in enumerate(args.args):
            need(arg.arg not in self.locals, "Duplicate parameter")
            t = self.annotation(arg.annotation)
            self.locals[arg.arg] = t
            param={"name": arg.arg, "type": t}
            if t==I:
                self.param_intervals[arg.arg]=integer_bound(param_bounds.get(idx,I32))
                param["interval"]=list(self.param_intervals[arg.arg])
            else:
                need(idx not in param_bounds,"Integer domain on non-integer parameter")
            self.params.append(param)
        self.result = self.annotation(node.returns)
        need(output_bound is None or self.result==I,"Integer domain on non-integer return")
        self.output_bound=integer_bound(output_bound if output_bound is not None else I32) if self.result==I else None

    def global_target(self, node):
        s = dotted(node)
        if not s:
            return None
        first, _, tail = s.partition(".")
        if first in self.locals:
            return None
        name = self.binding.get(first)
        return name + ("." + tail if tail else "") if name else None

    def annotation(self, node):
        if isinstance(node, ast.Name) and node.id in ("int", "bool", "str") and node.id not in self.binding:
            return {"kind": node.id}
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            ans = {"kind": "union", "items": [self.annotation(node.left), self.annotation(node.right)]}
            need(len(alternatives(ans, self.defs)) > 1, "Empty union")
            return ans
        name = self.global_target(node)
        need(name in self.defs, "Unsupported type annotation")
        t = ref(name)
        alternatives(t, self.defs)
        return t

    def make(self, node, op, t, interval=None, **data):
        ans = {"op": op, "type": t, "span": span(node), **data}
        if t == I:
            if interval is None:
                interval = I32
            need(I64[0] <= interval[0] <= interval[1] <= I64[1], "Unproved integer range")
            ans["interval"] = list(interval)
        return ans

    def int_op(self, node, op, left, right):
        need(left["type"] == right["type"] == I, "Integer operator needs exact integers")
        lo, hi = left["interval"]
        l2, h2 = right["interval"]
        if op == "add":
            lim = (lo + l2, hi + h2)
        elif op == "subtract":
            lim = (lo - h2, hi - l2)
        else:
            # Positive literal divisor; Python floor for negatives, not truncation.
            need(l2 == h2 and l2 > 0, "Floor division requires proved positive constant")
            lim = (lo // l2, hi // l2)
        return self.make(node, op, I, lim, left=left, right=right)

    def boolean(self, expr):
        need(expr["type"] == B, "Strict boolean required")
        return expr

    def expression(self, n):
        if isinstance(n, ast.Constant):
            types = {int: I, bool: B, str: T}
            t = types.get(type(n.value))
            need(t is not None, "Unsupported literal")
            return self.make(n, "literal", t, (n.value, n.value) if t == I else None, value=n.value)
        if isinstance(n, ast.Name):
            need(n.id in self.locals, f"Unresolved local {n.id}")
            return self.make(n, "arg", self.locals[n.id], self.param_intervals.get(n.id), name=n.id)
        if isinstance(n, ast.Attribute):
            target = self.global_target(n)
            if target:
                enum, _, member = target.rpartition(".")
                d = self.defs.get(enum)
                need(d and d["kind"] == "enum" and member in [m["name"] for m in d["members"]],
                     "Unresolved enum member")
                return self.make(n, "enum", ref(enum), name=enum, member=member)
            val = self.expression(n.value)
            t = val["type"]
            need(t["kind"] == "ref", "Field receiver must be a nominal record")
            d = self.defs[t["name"]]
            need(d["kind"] == "record", "Field receiver must be a declared record")
            fields = [(i,f) for i,f in enumerate(d["fields"]) if f["name"] == n.attr]
            need(len(fields) == 1, "Unresolved field")
            idx, field = fields[0]
            bound=self.field_bounds.get((t["name"],n.attr))
            need(bound is None or field["type"]==I,"Integer domain on non-integer field")
            return self.make(n, "field", field["type"], integer_bound(bound) if bound is not None else None,
                             value=val, record=t["name"], index=idx)
        if isinstance(n, ast.UnaryOp):
            value = self.expression(n.operand)
            if isinstance(n.op, ast.Not):
                return self.make(n, "not", B, value=self.boolean(value))
            if isinstance(n.op, ast.USub):
                need(value["type"] == I, "Unary minus requires integer")
                lo,hi = value["interval"]
                return self.make(n, "negate", I, (-hi,-lo), value=value)
        if isinstance(n, ast.BinOp):
            op = {ast.Add:"add", ast.Sub:"subtract", ast.FloorDiv:"floor-divide"}.get(type(n.op))
            need(op, "Unmodeled binary operation")
            return self.int_op(n, op, self.expression(n.left), self.expression(n.right))
        if isinstance(n, ast.BoolOp):
            op = {ast.And:"and", ast.Or:"or"}.get(type(n.op))
            need(op and len(n.values) >= 2, "Unmodeled boolean operation")
            return self.make(n, op, B, values=[self.boolean(self.expression(v)) for v in n.values])
        if isinstance(n, ast.Compare):
            need(len(n.ops) == len(n.comparators) == 1, "Chained comparison outside subset")
            l,r = self.expression(n.left),self.expression(n.comparators[0])
            op={ast.Eq:"equal",ast.NotEq:"not-equal",ast.Lt:"less",ast.LtE:"at-most",
                ast.Gt:"greater",ast.GtE:"at-least",ast.Is:"identity",ast.IsNot:"not-identical"}.get(type(n.ops[0]))
            need(op, "Unmodeled comparison")
            lt,rt=l["type"],r["type"]
            if op in {"identity","not-identical"}:
                need(lt == rt and lt["kind"]=="ref" and self.defs[lt["name"]]["kind"]=="enum",
                     "Identity requires same enum")
            elif op in {"equal","not-equal"}:
                need(lt==rt and lt in (I,B,T), "Equality requires same exact scalar type")
            else:
                need(lt==rt==I, "Ordered comparison requires integers")
            return self.make(n, op, B, left=l, right=r)
        if isinstance(n, ast.Call):
            return self.call(n)
        raise LoweringRefusal(f"Unmodeled expression {type(n).__name__} at {span(n)}")

    def call(self,n):
        if isinstance(n.func,ast.Name) and n.func.id in {"min","max"} and n.func.id not in self.locals and n.func.id not in self.binding:
            need(len(n.args)>=2 and not n.keywords, "min/max requires explicit integers")
            values=[self.expression(x) for x in n.args]
            need(all(v["type"]==I for v in values),"min/max requires integers")
            fn=min if n.func.id=="min" else max
            lim=(fn(v["interval"][0] for v in values),fn(v["interval"][1] for v in values))
            return self.make(n,n.func.id,I,lim,values=values)
        name=self.global_target(n.func)
        d=self.defs.get(name)
        need(d and d["kind"]=="record", "Call must be an unshadowed modeled builtin or record")
        need(not d["deferred_methods"], "Constructor has deferred methods")
        fields=d["fields"]
        need(all(f["default"]["kind"]=="required" for f in fields), "Default construction unmodeled")
        need(len(n.args)<=len(fields), "Constructor positional arity")
        ordered=[(i,x) for i,x in enumerate(n.args)]
        names=[f["name"] for f in fields]
        for kw in n.keywords:
            need(kw.arg in names, "Unresolved constructor keyword")
            ordered.append((names.index(kw.arg),kw.value))
        need(sorted(i for i,_ in ordered)==list(range(len(fields))), "Constructor argument mismatch")
        assignments=[]
        for i,node in ordered:
            val=self.expression(node)
            need(assignable(val["type"],fields[i]["type"],self.defs),"Constructor field type mismatch")
            assignments.append({"index":i,"value":val})
        return self.make(n,"record",ref(name),name=name,field_count=len(fields),assignments=assignments)

    def pattern(self,n,admitted):
        if isinstance(n,ast.MatchAs) and not(n.name or n.pattern):
            return None
        if isinstance(n,ast.MatchOr):
            tags=[]
            for pat in n.patterns:
                names=self.pattern(pat,admitted)
                need(names is not None,"Wildcard inside OR pattern")
                tags.extend(names)
            need(len(tags)==len(set(tags)),"Duplicate OR tag")
            return tags
        if isinstance(n,ast.MatchClass) and not(n.patterns or n.kwd_attrs or n.kwd_patterns):
            name=self.global_target(n.cls)
            need(name in admitted,"Unresolved/non-nominal match class")
            return [name]
        raise LoweringRefusal("Unmodeled pattern")

    def statements(self,body):
        out=[]
        terminal=False
        for st in body:
            need(not terminal,"Unreachable statement is not ignored")
            if isinstance(st,ast.Return):
                need(st.value is not None,"Bare return")
                x=self.expression(st.value)
                need(assignable(x["type"],self.result,self.defs),"Return type mismatch")
                if self.output_bound is not None:
                    lo,hi=x["interval"]
                    need(self.output_bound[0]<=lo<=hi<=self.output_bound[1],
                         "Integer return exceeds proved output domain")
                out.append({"op":"return","value":x,"span":span(st)})
                terminal=True
            elif isinstance(st,ast.If):
                cond=self.boolean(self.expression(st.test))
                left,lt=self.statements(st.body)
                right,rt=self.statements(st.orelse)
                out.append({"op":"if","condition":cond,"then":left,"otherwise":right,"span":span(st)})
                terminal=lt and rt
            elif isinstance(st,ast.Match):
                subject=self.expression(st.subject)
                options=alternatives(subject["type"],self.defs)
                need(all(t["kind"]=="ref" and self.defs[t["name"]]["kind"]=="record" for t in options),
                     "Match requires a closed nominal record type")
                admitted={t["name"] for t in options}
                seen=set(); cases=[]; all_terminal=True
                for c in st.cases:
                    need(c.guard is None,"Guarded pattern outside subset")
                    need(seen!=admitted,"Unreachable match arm")
                    tags=self.pattern(c.pattern,admitted)
                    actual=set(tags) if tags is not None else admitted-seen
                    need(actual and not seen&actual,"Overlapping match arms")
                    seen.update(actual)
                    body,term=self.statements(c.body)
                    cases.append({"tags":tags,"body":body,"span":span(c.pattern)})
                    all_terminal=all_terminal and term
                out.append({"op":"match","subject":subject,"cases":cases,"span":span(st)})
                terminal=seen==admitted and all_terminal
            else:
                raise LoweringRefusal(f"Unmodeled statement {type(st).__name__} at {span(st)}")
        return out,terminal

    def lower(self):
        stmts=self.node.body
        # A leading docstring is a declaration, not an executed expression.
        if stmts and isinstance(stmts[0],ast.Expr) and isinstance(stmts[0].value,ast.Constant) and type(stmts[0].value.value) is str:
            stmts=stmts[1:]
        statements,terminal=self.statements(stmts)
        need(terminal,"Unproved total return")
        return {"parameters":self.params,"return":self.result,
                "return_interval":list(self.output_bound) if self.output_bound is not None else None,
                "body":statements,"span":span(self.node)}


def check_bundle(modules,layout,report):
    """Revalidate both independent static analyses against exact bytes."""
    need(layout.get("format")=="static-python-layout-v1","Wrong layout format")
    need(report.get("schema")=="python-static-body-plan/v1","Wrong flow format")
    try:
        # Bind the separately generated manifests to exact source, not a mutable filename or caller assertion.
        files={m["path"]:modules[m["name"]] for m in layout["modules"]}
        need(set(m["name"] for m in layout["modules"])==set(modules),"Layout source set differs")
        need(extract_schema(files)==layout,"Source/layout mismatch")
        fresh=plan(modules,report["roots"])
        need(fresh==report,"Source/flow mismatch")
        need(not report["blockers"],"Flow blockers: "+str(report["blockers"]))
        quarantined=[m["name"] for m in layout["modules"]
                     if m["name"] in report["body_modules"] and
                     (m.get("eager_initialization_quarantined") or m.get("quarantined_dependencies"))]
        need(not quarantined,"Selected source module has quarantined initialization: "+", ".join(quarantined))
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
        if isinstance(exc,LoweringRefusal):
            raise
        raise LoweringRefusal(f"Malformed or unsupported static input: {type(exc).__name__}") from exc


def lower_program(modules,layout,report, *, parameter_bounds=None, field_bounds=None, result_bounds=None):
    check_bundle(modules,layout,report)
    try:
        need(not any(report["edges"].values()),"Body call closure not yet admitted")
        defs=layout["definitions"]
        parameter_bounds={} if parameter_bounds is None else parameter_bounds
        field_bounds={} if field_bounds is None else field_bounds
        result_bounds={} if result_bounds is None else result_bounds
        need(set(parameter_bounds)<=set(report["reachable"]) and set(result_bounds)<=set(report["reachable"]),
             "Unknown bounded function")
        for (record,field),bound in field_bounds.items():
            need(record in defs and defs[record]["kind"]=="record" and
                 any(f["name"]==field and f["type"]==I for f in defs[record]["fields"]),
                 "Unknown bounded field")
            integer_bound(bound)
        result={}
        for q in report["reachable"]:
            mod,name=q.rsplit(".",1)
            tree=ast.parse(modules[mod],filename=mod)
            choices=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name]
            need(len(choices)==1,"Unresolved ordinary function")
            result[q]={"source_sha256":sha(modules[mod]),
                       **LowerBody(mod,choices[0],tree,defs,param_bounds=parameter_bounds.get(q),
                                   field_bounds=field_bounds,output_bound=result_bounds.get(q)).lower()}
        return {
            "format":"typed-static-ir-v1",
            "roots":report["roots"],
            "functions":result,
            "definitions":defs,
            "layout_sha256":sha(json.dumps(layout,sort_keys=True,separators=(",",":")).encode()),
            "flow_sha256":sha(json.dumps(report,sort_keys=True,separators=(",",":")).encode()),
            "evidence":"Typed static subset only; input construction validity and profile relations remain external obligations.",
        }
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
        if isinstance(exc,LoweringRefusal):
            raise
        raise LoweringRefusal(f"Malformed or unsupported static input: {type(exc).__name__}") from exc


class Interpreter:
    """Authored IR evaluator. Does not read, compile or run source."""
    def __init__(self,env):
        self.env=env;self.remaining=MAX_WORK
    def step(self):
        self.remaining-=1
        need(self.remaining>=0,"Evaluation fuel depleted")
    def value(self,e):
        self.step();op=e["op"]
        if op=="literal": ans=e["value"]
        elif op=="arg": ans=self.env[e["name"]]
        elif op=="enum": ans=["e",e["name"],e["member"]]
        elif op=="field":
            rec=self.value(e["value"])
            need(rec[:2]==["r",e["record"]],"Record tag mismatch")
            ans=rec[2+e["index"]]
        elif op=="record":
            ans=["r",e["name"]]+[None]*e["field_count"]
            for arg in e["assignments"]:
                ans[2+arg["index"]]=self.value(arg["value"])
        elif op=="not": ans=not self.value(e["value"])
        elif op=="negate": ans=-self.value(e["value"])
        elif op=="and": ans=all(self.value(v) for v in e["values"])
        elif op=="or": ans=any(self.value(v) for v in e["values"])
        elif op in ("min","max"):
            vals=[self.value(v) for v in e["values"]]
            ans=min(vals) if op=="min" else max(vals)
        else:
            a,b=self.value(e["left"]),self.value(e["right"])
            if op=="add": ans=a+b
            elif op=="subtract": ans=a-b
            elif op=="floor-divide": ans=a//b
            elif op in ("equal","identity"): ans=a==b
            elif op in ("not-equal","not-identical"): ans=a!=b
            elif op=="less": ans=a<b
            elif op=="at-most": ans=a<=b
            elif op=="greater": ans=a>b
            elif op=="at-least": ans=a>=b
            else: raise LoweringRefusal("Unknown IR expression")
        if e["type"]==I:
            need(type(ans) is int and e["interval"][0]<=ans<=e["interval"][1],"Integer proof violated")
        return ans
    def body(self,statements):
        for st in statements:
            self.step();op=st["op"]
            if op=="return":
                return True,self.value(st["value"])
            if op=="if":
                sub=st["then"] if self.value(st["condition"]) else st["otherwise"]
            elif op=="match":
                v=self.value(st["subject"]);sub=[]
                for c in st["cases"]:
                    if c["tags"] is None or v[1] in c["tags"]:
                        sub=c["body"];break
            else: raise LoweringRefusal("Unknown IR statement")
            did_return,value=self.body(sub)
            if did_return:
                return True,value
        return False,None


def interpret(program,name,args):
    """Evaluate only in-memory IR produced by lower_program, with codec shape guards.

    The caller still must establish the profile-specific domain (including
    source constructor invariants). This is not a trusted runner for foreign IR.
    """
    need(program.get("format")=="typed-static-ir-v1" and name in program["roots"],"Unadmitted IR root")
    f=program["functions"][name]
    defs=program["definitions"]
    try:
        inc=Codec(defs,{"kind":"tuple-fixed","items":[p["type"] for p in f["parameters"]]})
        out=Codec(defs,f["return"])
        typed=inc.decode(inc.encode(args))
        env=dict(zip((p["name"] for p in f["parameters"]),typed[1:]))
        for param in f["parameters"]:
            if "interval" in param:
                lo,hi=param["interval"]
                need(lo<=env[param["name"]]<=hi,"Argument outside proved integer domain")
        returned,result=Interpreter(env).body(f["body"])
        need(returned,"No returned result")
        return out.decode(out.encode(result))
    except TransportRefusal as exc:
        raise LoweringRefusal(f"Typed observation refused: {exc}") from exc
