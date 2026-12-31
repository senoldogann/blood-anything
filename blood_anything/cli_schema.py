"""Declarative argparse schema and explicit valid-domain argv parser."""

import ast
from dataclasses import dataclass
import keyword
import re

from .python_source import UnsupportedSource

_MAX_POSITIONS=4
_MAX_FLAGS=4
_MAX_TOKENS=16
_MAX_ALIASES=4


class SchemaError(UnsupportedSource):
    """Argument schema or transport outside the admitted subset."""


def need(condition,message):
    if not condition: raise SchemaError(message)


def name_ok(name):
    return (type(name) is str and name.isascii() and name.isidentifier()
            and not keyword.iskeyword(name) and not name.startswith("_")
            and name not in ("help",))


def text_ok(value):
    return value is None or (type(value) is str and len(value)<=256
                             and all(32<=ord(c)<=126 for c in value))


def alias_ok(value):
    return (type(value) is str and len(value)<=32
            and re.fullmatch(r"(?:--[A-Za-z0-9][A-Za-z0-9-]*|-[A-Za-z][A-Za-z0-9-]*)",value) is not None
            and value not in ("-h","--help"))


def derived_dest(aliases):
    option=next((x for x in aliases if x.startswith("--")),aliases[0])
    return option.lstrip("-").replace("-","_")


@dataclass(frozen=True,slots=True)
class Position:
    name: str
    metavar: str | None=None
    help: str | None=None


@dataclass(frozen=True,slots=True)
class Flag:
    dest: str
    aliases: tuple[str,...]
    help: str | None=None


@dataclass(frozen=True,slots=True)
class CliSchema:
    positionals: tuple[Position,...]
    flags: tuple[Flag,...]
    max_tokens: int=_MAX_TOKENS


def check_schema(schema):
    need(type(schema) is CliSchema and type(schema.positionals) is tuple
         and type(schema.flags) is tuple and len(schema.positionals)<=_MAX_POSITIONS
         and len(schema.flags)<=_MAX_FLAGS and type(schema.max_tokens) is int
         and schema.max_tokens==_MAX_TOKENS,"invalid finite CLI schema")
    destinations=set()
    aliases=set()
    for pos in schema.positionals:
        need(type(pos) is Position and name_ok(pos.name) and pos.name not in destinations
             and text_ok(pos.metavar) and text_ok(pos.help),"invalid positional declaration")
        destinations.add(pos.name)
    for flag in schema.flags:
        need(type(flag) is Flag and type(flag.aliases) is tuple
             and 1<=len(flag.aliases)<=_MAX_ALIASES
             and all(alias_ok(a) for a in flag.aliases) and len(set(flag.aliases))==len(flag.aliases)
             and not aliases.intersection(flag.aliases) and name_ok(flag.dest)
             and flag.dest==derived_dest(flag.aliases) and flag.dest not in destinations
             and text_ok(flag.help),"invalid or ambiguous store_true declaration")
        destinations.add(flag.dest);aliases.update(flag.aliases)


def _literal_string(node):
    need(type(node) is ast.Constant and type(node.value) is str and text_ok(node.value),
         "expected bounded printable ASCII metadata/name")
    return node.value


def _declaration(call,parser):
    match call:
        case ast.Call(func=ast.Attribute(value=ast.Name(id=receiver),attr="add_argument"),
                      args=args,keywords=keywords) if receiver==parser:
            need(bool(args) and all(kw.arg is not None for kw in keywords),"invalid argument declaration")
            names=tuple(_literal_string(arg) for arg in args)
            kw={item.arg:item.value for item in keywords}
            need(len(kw)==len(keywords),"duplicate argument keyword")
            help_text=_literal_string(kw["help"]) if "help" in kw else None
            if len(names)==1 and not names[0].startswith("-"):
                need(set(kw)<={"type","help","metavar"} and "type" in kw
                     and type(kw["type"]) is ast.Name and kw["type"].id=="int",
                     "only required integer positionals supported")
                metavar=_literal_string(kw["metavar"]) if "metavar" in kw else None
                return Position(names[0],metavar,help_text)
            need(set(kw)<={"action","help"} and "action" in kw
                 and _literal_string(kw["action"])=="store_true",
                 "only literal store_true flag declarations supported")
            need(all(alias_ok(alias) for alias in names),"invalid/reserved flag alias")
            return Flag(derived_dest(names),names,help_text)
    raise SchemaError("unknown parser method or dynamic declaration")


def parse_argparse_schema(function):
    """Read an ordinary literal parser blueprint; do not execute Python."""
    need(type(function) is ast.FunctionDef and name_ok(function.name)
         and function.name not in ("argparse", "int")
         and not function.decorator_list and function.returns is None
         and not function.type_params and function.type_comment is None,
         "invalid parser blueprint function")
    args=function.args
    need(not (args.posonlyargs or args.args or args.kwonlyargs or args.vararg
              or args.kwarg or args.defaults or args.kw_defaults),
         "parser blueprint must take no parameters")
    body=function.body
    if (body and type(body[0]) is ast.Expr and type(body[0].value) is ast.Constant
            and type(body[0].value.value) is str):
        body=body[1:]
    need(len(body)>=2 and len(body)<=2+_MAX_POSITIONS+_MAX_FLAGS,"invalid parser blueprint length")
    match body[0]:
        case ast.Assign(targets=[ast.Name(id=parser)],type_comment=None,
                        value=ast.Call(func=ast.Attribute(value=ast.Name(id="argparse"),attr="ArgumentParser"),
                                       args=[],keywords=[])):
            need(name_ok(parser) and parser not in ("argparse","int"),"invalid parser binding")
        case _:
            raise SchemaError("expected ordinary no-option ArgumentParser")
    match body[-1]:
        case ast.Return(value=ast.Call(func=ast.Attribute(value=ast.Name(id=receiver),attr="parse_args"),
                                      args=[],keywords=[])) if receiver==parser:
            pass
        case _:
            raise SchemaError("expected exact parser.parse_args return")
    positionals=[];flags=[]
    for statement in body[1:-1]:
        need(type(statement) is ast.Expr,"parser blueprint supports literal add_argument only")
        item=_declaration(statement.value,parser)
        if type(item) is Position: positionals.append(item)
        else: flags.append(item)
    result=CliSchema(tuple(positionals),tuple(flags))
    check_schema(result)
    return result


def schema_domains(schema,domains):
    check_schema(schema)
    need(type(domains) is tuple and len(domains)==len(schema.positionals),
         "explicit positional domain arity mismatch")
    for d in domains:
        need(type(d) is tuple and len(d)==2 and all(type(n) is int for n in d)
             and 0<=d[0]<=d[1]<=9999,"invalid declared integer interval")
    # Flags retain argparse bool semantics in the source adapter's Namespace;
    # canonical transport uses 0/1 i32 internal root parameters.
    return domains+((0,1),)*len(schema.flags)


def parse_schema_args(schema,domains,argv):
    schema_domains(schema,domains)
    need(type(argv) is tuple and len(argv)<=schema.max_tokens,"argv outside bounded token count")
    lookup={alias:index for index,flag in enumerate(schema.flags) for alias in flag.aliases}
    flags=[0]*len(schema.flags)
    values=[]
    for token in argv:
        need(type(token) is str,"argv tokens must be strings")
        if token in lookup:
            flags[lookup[token]]=1
        else:
            need(1<=len(token)<=4 and all("0"<=c<="9" for c in token),
                 "argv token is neither exact flag alias nor bounded ASCII decimal")
            need(len(values)<len(domains),"too many positionals")
            lo,hi=domains[len(values)]
            value=int(token)
            need(lo<=value<=hi,"positional outside explicit declared domain")
            values.append(value)
    need(len(values)==len(domains),"missing required positional")
    return (*values,*flags)


def schema_record(schema: CliSchema) -> dict[str, object]:
    """Typed, independently checkable source-derived transport description."""
    check_schema(schema)
    return {
        "schema_version": 1,
        "max_tokens": schema.max_tokens,
        "positionals": [
            {"name": pos.name, "metavar": pos.metavar, "help": pos.help}
            for pos in schema.positionals
        ],
        "flags": [
            {"dest": flag.dest, "aliases": list(flag.aliases), "help": flag.help}
            for flag in schema.flags
        ],
        "duplicate_flags": "idempotent",
        "option_matching": "exact",
    }
