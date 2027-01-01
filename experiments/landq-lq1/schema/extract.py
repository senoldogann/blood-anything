"""Static, bounded declaration layouts. Nothing from a captured project is executed."""
from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
import hashlib
import io
import json
import keyword
import re
import tokenize
from typing import Any

Obj = dict[str, Any]
MAX_FILES = 64
MAX_FILE = 256 * 1024
MAX_BUNDLE = 2 * 1024 * 1024
MAX_NODES = 32000
MAX_TYPE_DEPTH = 24
PRIMITIVES = {'int','bool','str','float'}
COLLECTIONS = {
    'builtins.tuple':'tuple', 'builtins.frozenset':'frozenset',
    'collections.abc.Mapping':'mapping', 'collections.abc.Sequence':'sequence',
}
FROM_STD = {
    ('dataclasses','dataclass'), ('enum','Enum'), ('collections.abc','Mapping'),
    ('collections.abc','Sequence'),
}
ATOMS = PRIMITIVES | {'frozenset','tuple'}


def canonical_bytes(manifest: Obj) -> bytes:
    return (json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                       allow_nan=False, separators=(',',':')) + '\n').encode('ascii')


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ident(name: str) -> bool:
    return name.isascii() and name.isidentifier() and not keyword.iskeyword(name)


def path_info(path: str, root: str) -> tuple[str,bool]:
    if not path.startswith(root+'/') or not path.endswith('.py'):
        raise ValueError(f'not a source module path: {path!r}')
    parts = path[len(root)+1:-3].split('/')
    if not all(ident(p) for p in parts):
        raise ValueError(f'noncanonical module path: {path!r}')
    package = parts[-1] == '__init__'
    if package:
        parts.pop()
    if not parts or '__init__' in parts:
        raise ValueError(f'invalid module identity: {path!r}')
    return '.'.join(parts),package


@dataclass(frozen=True)
class Module:
    name: str
    path: str
    package: bool
    tree: ast.Module
    raw: bytes
    offsets: tuple[int,...]

    def span(self, node: ast.stmt) -> Obj:
        offset = self.offsets[node.lineno-1]+node.col_offset
        if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and node.decorator_list:
            first = node.decorator_list[0]
            line = self.offsets[first.lineno-1]
            # A parenthesized decorator expression can begin on a later line, in
            # which case find its actual decorator marker rather than the expression.
            for lineno in range(first.lineno-1,-1,-1):
                line = self.offsets[lineno]
                end = self.offsets[lineno+1] if lineno+1<len(self.offsets) else len(self.raw)
                rawline = self.raw[line:end].lstrip(b' \t\f')
                if rawline.startswith(b'@'):
                    offset = end-len(rawline)
                    break
        end = self.offsets[node.end_lineno-1]+node.end_col_offset
        return {'start':offset,'end':end,'sha256':digest(self.raw[offset:end])}

    def import_from(self, stmt: ast.ImportFrom) -> str:
        suffix = stmt.module.split('.') if stmt.module else []
        if not stmt.level:
            return '.'.join(suffix)
        p = self.name.split('.') if self.package else self.name.split('.')[:-1]
        if stmt.level > len(p):
            return ''
        return '.'.join(p[:len(p)-stmt.level+1] + suffix)


def parse(files: dict[str,bytes], root: str) -> dict[str,Module]:
    if not root or any(not ident(p) for p in root.split('/')):
        raise ValueError('invalid source root')
    if not 1<=len(files)<=MAX_FILES or any(type(p) is not str or type(s) is not bytes for p,s in files.items()):
        raise ValueError('invalid source bundle')
    if sum(map(len,files.values()))>MAX_BUNDLE:
        raise ValueError('source bundle too large')
    modules={}
    for path,raw in sorted(files.items()):
        if len(raw)>MAX_FILE:
            raise ValueError(f'file too large: {path}')
        name,pkg=path_info(path,root)
        if name.split('.')[0] in {'enum','dataclasses','collections','builtins','re'}:
            raise ValueError(f'captured source shadows a recognized standard module: {name}')
        if name in modules:
            raise ValueError(f'duplicate module identity: {name}')
        try:
            enc,_ = tokenize.detect_encoding(io.BytesIO(raw).readline)
            if enc!='utf-8' or b'\x00' in raw:
                raise ValueError('only UTF-8 without byte order mark is supported')
            tree = ast.parse(raw.decode('utf-8'),filename=path)
        except (SyntaxError,UnicodeError,RecursionError,ValueError) as err:
            raise ValueError(f'cannot parse {path}: {err}') from err
        if sum(1 for _ in ast.walk(tree))>MAX_NODES:
            raise ValueError(f'AST too large: {path}')
        starts=(0,*(m.end() for m in re.finditer(rb'\r\n|\n|\r',raw)))
        modules[name]=Module(name,path,pkg,tree,raw,starts)
    return modules


class Unsupported(Exception):
    """Ordinary source construct outside this declaration-only profile."""


def need(condition: bool, why: str) -> None:
    if not condition:
        raise Unsupported(why)


def doc_or_pass(node: ast.stmt) -> bool:
    return (isinstance(node, ast.Pass) or
            isinstance(node, ast.Expr) and isinstance(node.value,ast.Constant) and type(node.value.value) is str)


def assigned(stmt: ast.stmt) -> list[str]:
    if isinstance(stmt,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
        return [stmt.name]
    if isinstance(stmt,(ast.Import,ast.ImportFrom)):
        return [a.asname or a.name.split('.')[0] for a in stmt.names]
    if isinstance(stmt,(ast.Assign,ast.AnnAssign,ast.TypeAlias)):
        targets=stmt.targets if isinstance(stmt,ast.Assign) else [stmt.target if isinstance(stmt,ast.AnnAssign) else stmt.name]
        return [s.id for t in targets for s in ast.walk(t) if isinstance(s,ast.Name) and isinstance(s.ctx,ast.Store)]
    return []


def literal(node: ast.expr, depth: int=0) -> Obj:
    need(depth <= MAX_TYPE_DEPTH, 'default nesting limit')
    if isinstance(node,ast.Tuple):
        need(len(node.elts)<=128,'literal tuple too large')
        return {'kind':'tuple','value':[literal(x,depth+1) for x in node.elts]}
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub) and isinstance(node.operand,ast.Constant) and type(node.operand.value) is int:
        value = -node.operand.value
    elif isinstance(node,ast.Constant):
        value=node.value
    else:
        raise Unsupported('nonliteral default or enum value')
    if value is None:
        kind='none'
    elif type(value) is bool:
        kind='bool'
    elif type(value) is int and value.bit_length()<=128:
        kind='int'
    elif type(value) is str and len(value)<=4096:
        kind='str'
    else:
        raise Unsupported('literal outside admitted range/type')
    return {'kind':kind,'value':value}


def compatible(value: Obj, t: Obj) -> bool:
    if t['kind']=='union':
        return any(compatible(value,v) for v in t['items'])
    if t['kind'] in {'tuple','tuple-fixed'}:
        return (value['kind']=='tuple' and
            (all(compatible(v,t['item']) for v in value['value']) if t['kind']=='tuple'
             else len(value['value'])==len(t['items']) and all(compatible(v,x) for v,x in zip(value['value'],t['items']))))
    return t['kind']==value['kind']


class Extractor:
    def __init__(self, m: Module, modules: dict[str,Module], definitions: dict[str,Obj], diagnostics: list[Obj], known_types: set[str]):
        self.m=m
        self.modules=modules
        self.known_types=known_types
        self.definitions=definitions
        self.diagnostics=diagnostics
        names=[n for stmt in m.tree.body for n in assigned(stmt)]
        self.forbidden={n for n,count in Counter(names).items() if count>1 or n in ATOMS or n=='ValueError' or not ident(n)}
        self.known_header_names=set()
        self.symbols:dict[str,str]={n:'builtins.'+n for n in ATOMS if n not in self.forbidden}

    def report(self, node: ast.stmt, scope: str, code: str, why: str) -> None:
        self.diagnostics.append({'path':self.m.path,'scope':scope,'code':code,'reason':why,'span':self.m.span(node)})

    def bind(self, short: str, full: str) -> None:
        need(short not in self.forbidden and short not in self.symbols,'ambiguous or shadowed binding')
        self.symbols[short]=full

    def symbol(self,node: ast.expr) -> str:
        if isinstance(node,ast.Name) and node.id in self.symbols:
            return self.symbols[node.id]
        raise Unsupported('unsupported or unresolved name: '+(node.id if isinstance(node,ast.Name) else type(node).__name__))

    def annotation(self,node: ast.expr,depth: int=0) -> Obj:
        need(depth<=MAX_TYPE_DEPTH,'annotation depth exceeded')
        if isinstance(node,ast.Constant) and node.value is None:
            return {'kind':'none'}
        if isinstance(node,ast.Name):
            sym=self.symbol(node)
            if sym.removeprefix('builtins.') in PRIMITIVES and sym.startswith('builtins.'):
                return {'kind':sym.split('.')[-1]}
            need(sym in self.definitions,'name has no fully admitted data layout: '+sym)
            return {'kind':'ref','name':sym}
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.BitOr):
            items=[]
            for n in (node.left,node.right):
                t=self.annotation(n,depth+1)
                items.extend(t['items'] if t['kind']=='union' else [t])
            need(len(items)<=64 and len({canonical_bytes(i) for i in items})==len(items),'duplicate/oversized union')
            return {'kind':'union','items':items}
        if isinstance(node,ast.Subscript):
            sym=self.symbol(node.value)
            kind=COLLECTIONS.get(sym)
            need(kind is not None,'unsupported parameterized type: '+sym)
            args=list(node.slice.elts) if isinstance(node.slice,ast.Tuple) else [node.slice]
            need(1<=len(args)<=64,'invalid parameter count')
            if kind=='tuple':
                if len(args)==2 and isinstance(args[1],ast.Constant) and args[1].value is Ellipsis:
                    return {'kind':'tuple','item':self.annotation(args[0],depth+1)}
                return {'kind':'tuple-fixed','items':[self.annotation(a,depth+1) for a in args]}
            if kind=='mapping':
                need(len(args)==2,'mapping needs key and value')
                return {'kind':'mapping','key':self.annotation(args[0],depth+1),'value':self.annotation(args[1],depth+1)}
            need(len(args)==1,'collection needs one item annotation')
            return {'kind':kind,'item':self.annotation(args[0],depth+1)}
        raise Unsupported('unsupported annotation: '+type(node).__name__)

    def imports(self,node: ast.Import|ast.ImportFrom) -> None:
        changes=[]
        for a in node.names:
            short=a.asname or a.name
            need(ident(short) and (not a.asname or ident(a.name)),'wildcard or module import outside profile')
            if isinstance(node,ast.Import):
                need(a.name=='re','unsupported eager import: '+a.name)
                full='re'
            else:
                origin=self.m.import_from(node)
                full=f'{origin}.{a.name}'
                if (origin,a.name) not in FROM_STD:
                    need(origin in self.modules,'import outside capture/standard profile: '+origin)
                    # Unavailable types (e.g. values with regex fields) are still
                    # inventoried imports, but may never resolve as a field/alias.
                    exported=any(a.name in assigned(s) for s in self.modules[origin].tree.body)
                    need(exported,'imported name not declared in captured module: '+full)
            changes.append((short,full))
        for short,full in changes:
            self.bind(short,full)

    def record(self,node: ast.ClassDef,scope: str) -> Obj:
        need(not node.bases and len(node.decorator_list)==1,'not a plain frozen dataclass')
        deco=node.decorator_list[0]
        need(isinstance(deco,ast.Call) and self.symbol(deco.func)=='dataclasses.dataclass','unsupported class decorator')
        need(not deco.args and len(deco.keywords)==1 and deco.keywords[0].arg=='frozen' and
             isinstance(deco.keywords[0].value,ast.Constant) and deco.keywords[0].value.value is True,'requires exact frozen=True')
        fields=[]; seen=set(); deferred=[]; has_default=False
        for s in node.body:
            if doc_or_pass(s):
                continue
            if isinstance(s,ast.FunctionDef):
                a=s.args
                need(s.name=='__post_init__' and not deferred and not s.decorator_list and not s.type_params and
                     not (a.posonlyargs or a.kwonlyargs or a.kw_defaults or a.defaults or a.vararg or a.kwarg) and
                     len(a.args)==1 and a.args[0].arg=='self' and a.args[0].annotation is None and
                     (s.returns is None or isinstance(s.returns,ast.Constant) and s.returns.value is None),
                     'custom class method or eager method header')
                deferred.append(s.name)
                self.report(s,scope+'.'+s.name,'constructor-body-deferred','layout does not verify this constructor invariant')
                continue
            need(isinstance(s,ast.AnnAssign) and isinstance(s.target,ast.Name) and bool(s.simple),'unsupported class member')
            n=s.target.id
            need(ident(n) and not n.startswith('_') and n not in seen,'duplicate or reserved field')
            need(not any(isinstance(i,ast.Name) and i.id in seen for i in ast.walk(s.annotation)),'class-local annotation shadowing')
            t=self.annotation(s.annotation)
            val={'kind':'required'}
            if s.value is not None:
                val=literal(s.value)
                need(compatible(val,t),'default not proven to match annotation')
                has_default=True
            else:
                need(not has_default,'required field after default')
            seen.add(n)
            fields.append({'name':n,'type':t,'default':val,'span':self.m.span(s)})
        return {'kind':'record','fields':fields,'deferred_methods':deferred}

    def enum(self,node: ast.ClassDef) -> Obj:
        need(not node.decorator_list and len(node.bases)==1 and self.symbol(node.bases[0])=='enum.Enum','unsupported enum base')
        members=[]; names=set(); values=set()
        for s in node.body:
            if doc_or_pass(s):
                continue
            need(isinstance(s,ast.Assign) and len(s.targets)==1 and isinstance(s.targets[0],ast.Name),'enum members must be literal assignments')
            n=s.targets[0].id; v=literal(s.value)
            need(ident(n) and not n.startswith('_') and n not in {'name','value','mro'} and n not in names and v['kind'] in {'int','str'},'invalid enum member')
            need(v['value'] not in values,'enum aliases are not admitted')
            values.add(v['value']); names.add(n)
            members.append({'name':n,'value':v,'span':self.m.span(s)})
        need(bool(members),'empty enum')
        return {'kind':'enum','members':members}

    def inert_type(self, node: ast.expr, depth: int=0) -> bool:
        """Conservative syntax check for eager header work, not a wire type checker."""
        if depth>MAX_TYPE_DEPTH:
            return False
        if isinstance(node,ast.Constant):
            return node.value is None or node.value is Ellipsis
        if isinstance(node,ast.Name):
            symbol=self.symbols.get(node.id)
            return (node.id in self.known_header_names or symbol in self.known_types
                or symbol in self.definitions or symbol in COLLECTIONS
                or symbol in {'builtins.'+name for name in PRIMITIVES})
        if isinstance(node,ast.Attribute):
            return (isinstance(node.value,ast.Name) and self.symbols.get(node.value.id)=='re'
                    and node.attr=='Pattern')
        if isinstance(node,ast.Subscript):
            allowed = (isinstance(node.value,ast.Name) and self.symbols.get(node.value.id) in COLLECTIONS
                       or isinstance(node.value,ast.Attribute) and self.inert_type(node.value,depth+1))
            args=node.slice.elts if isinstance(node.slice,ast.Tuple) else [node.slice]
            return allowed and all(self.inert_type(arg,depth+1) for arg in args)
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.BitOr):
            return self.inert_type(node.left,depth+1) and self.inert_type(node.right,depth+1)
        return False

    def inert_function_header(self,node: ast.FunctionDef|ast.AsyncFunctionDef) -> bool:
        if node.type_params or node.decorator_list:
            return False
        a=node.args
        for param in [*a.posonlyargs,*a.args,*a.kwonlyargs,a.kwarg,a.vararg]:
            if param is not None and param.annotation is not None and not self.inert_type(param.annotation):
                return False
        for item in [*a.defaults,*a.kw_defaults]:
            if item is not None:
                literal(item)
        return node.returns is None or self.inert_type(node.returns)

    def has_safe_inert_header(self,node: ast.stmt, scope: str) -> bool:
        try:
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                return self.inert_function_header(node)
            if isinstance(node,ast.ClassDef):
                if node.type_params or node.keywords:
                    return False
                if node.decorator_list:
                    if node.bases or len(node.decorator_list)!=1:
                        return False
                    d=node.decorator_list[0]
                    if not (isinstance(d,ast.Call) and self.symbol(d.func)=='dataclasses.dataclass' and
                        not d.args and len(d.keywords)==1 and d.keywords[0].arg=='frozen' and
                        isinstance(d.keywords[0].value,ast.Constant) and d.keywords[0].value.value is True):
                        return False
                    field_names=set()
                    has_default=False
                    for member in node.body:
                        if doc_or_pass(member):
                            continue
                        if isinstance(member,ast.FunctionDef) and member.name=='__post_init__' and self.inert_function_header(member):
                            annotated = [member.returns, *(p.annotation for p in member.args.args)]
                            if any(isinstance(n,ast.Name) and n.id in field_names
                                   for a in annotated if a is not None for n in ast.walk(a)):
                                return False
                            continue
                        if not (isinstance(member,ast.AnnAssign) and isinstance(member.target,ast.Name)
                                and not member.target.id.startswith('_') and self.inert_type(member.annotation)):
                            return False
                        if (member.target.id in field_names or
                            any(isinstance(part,ast.Name) and part.id in field_names for part in ast.walk(member.annotation))):
                            return False
                        if member.value is not None:
                            literal(member.value)
                            has_default=True
                        elif has_default:
                            return False
                        field_names.add(member.target.id)
                    return True
                if len(node.bases)==1 and isinstance(node.bases[0],ast.Name):
                    base=node.bases[0].id
                    if base=='ValueError' and base not in self.forbidden and base not in self.symbols:
                        return all(doc_or_pass(s) for s in node.body)
                    if self.symbols.get(base)=='enum.Enum':
                        self.enum(node)
                        return True
                return False
            if isinstance(node,(ast.Assign,ast.TypeAlias)):
                target=node.name if isinstance(node,ast.TypeAlias) else node.targets[0] if len(node.targets)==1 else None
                return isinstance(target,ast.Name) and self.inert_type(node.value)
            return doc_or_pass(node)
        except Unsupported:
            return False

    def run(self, blocked_dependencies: list[str]) -> Obj:
        statements=[]; tainted=bool(blocked_dependencies)
        for node in self.m.tree.body:
            span=self.m.span(node)
            slots=assigned(node)
            name=slots[0] if len(slots)==1 else None
            scope=f'{self.m.name}.{name}' if name else self.m.name
            status='inventory'
            try:
                need(not any(n in self.forbidden for n in slots),'ambiguous or shadowed binding')
                if isinstance(node,(ast.ImportFrom,ast.Import)):
                    self.imports(node); status='import'
                elif doc_or_pass(node):
                    status='inert'
                elif isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    self.report(node,scope,'function-deferred','function header/body behavior not converted')
                    status='deferred'
                else:
                    if isinstance(node,ast.ClassDef):
                        need(not node.keywords and not node.type_params,'class keywords or type parameters')
                        if node.decorator_list:
                            d=self.record(node,scope)
                        else:
                            d=self.enum(node)
                    elif isinstance(node,(ast.Assign,ast.TypeAlias)):
                        if isinstance(node,ast.Assign):
                            need(len(node.targets)==1 and isinstance(node.targets[0],ast.Name),'unsupported assignment')
                        else:
                            need(not node.type_params,'generic type alias unsupported')
                        d={'kind':'alias','style':'lazy' if isinstance(node,ast.TypeAlias) else 'eager','target':self.annotation(node.value)}
                    else:
                        raise Unsupported('unsupported module statement: '+type(node).__name__)
                    self.bind(name,scope)
                    self.definitions[scope]={**d,'name':scope,'path':self.m.path,'span':span}
                    status='layout'
            except Unsupported as err:
                self.report(node,scope,'unsupported',str(err))
                status='unsupported'
            if isinstance(node,(ast.Import,ast.ImportFrom)):
                inert=status=='import'
            else:
                inert=self.has_safe_inert_header(node,scope)
            if not inert:
                self.report(node,scope,'unsafe-initializer','module layouts quarantined: eager initialization not proven inert')
                tainted=True
            if inert and isinstance(node,ast.ClassDef):
                self.known_header_names.add(node.name)
            statements.append({'node':type(node).__name__,'names':slots,'span':span,'status':status})
        if not tainted:
            self.known_types.update(f'{self.m.name}.{name}' for name in self.known_header_names)
        if tainted:
            # Nothing declared in a tainted initializer may be published as a
            # usable layout, even when the unknown statement follows the declaration.
            for stmt in statements:
                if stmt['status']=='layout':
                    stmt['status']='quarantined'
                    self.definitions.pop(self.m.name+'.'+stmt['names'][0],None)
        module={'name':self.m.name,'path':self.m.path,'sha256':digest(self.m.raw),'size':len(self.m.raw),'statements':statements}
        if tainted:
            module['eager_initialization_quarantined']=True
        if blocked_dependencies:
            module['quarantined_dependencies']=blocked_dependencies
        return module


def extract_schema(files: dict[str,bytes], *, source_root: str='src') -> Obj:
    """Inventory of captured top-level layouts, not an admission or execution receipt."""
    modules=parse(files,source_root)
    dependencies={n: set() for n in modules}
    for n,m in modules.items():
        parents=n.split('.')[:-1]
        for i in range(len(parents)):
            p='.'.join(parents[:i+1])
            if p not in modules or not modules[p].package:
                raise ValueError(f'uncaptured package initializer: {p}')
            dependencies[n].add(p)
        for node in m.tree.body:
            if isinstance(node,ast.ImportFrom):
                dst=m.import_from(node)
                if dst in modules:
                    dependencies[n].add(dst)
    result={}; definitions={}; diagnostics=[]; known_types=set()
    while len(result)<len(modules):
        ready=sorted(n for n,ds in dependencies.items() if n not in result and ds<=result.keys())
        if not ready:
            raise ValueError('cyclic source import graph')
        for n in ready:
            blocked=sorted(dep for dep in dependencies[n] if result[dep].get('eager_initialization_quarantined',False))
            result[n]=Extractor(modules[n],modules,definitions,diagnostics,known_types).run(blocked)
    return {'format':'static-python-layout-v1','runtime_verified':False,
            'modules':[result[n] for n in sorted(result)],
            'definitions':dict(sorted(definitions.items())),
            'diagnostics':sorted(diagnostics,key=lambda x:(x['path'],x['span']['start'],x['code']))}
