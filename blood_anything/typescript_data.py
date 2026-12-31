"""Independent neutral-record, lexical binding and bounded TS value proof.

The TypeScript AST parser is a trusted pinned frontend. The Python checker
validates its whole-source inventory, spans, restricted syntax/lexical scope,
and common typed IR proof; it is not a second general TypeScript parser.
"""

from hashlib import sha256
import json
import re

from .data_ir import (
    I32, Call, Fold, Function, I32Binary, Let, Lit, Program, Ref, TsDomain,
    VectorT, _admit_ts_case_argv, check_ts_data, predict_ts_data, validate_ts_data_argv,
)
from .evidence import Observation
from .frontend import FrontendUnavailable
from .python_source import UnsupportedSource

PROFILE="typescript/bounded-data-function/v1"
PARSER_PIN="6.0.3"
MAX_SOURCE_BYTES=4096
MAX_RESPONSE_BYTES=65536
_IDENTIFIER=re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*",re.ASCII)
_NUMBER=re.compile(r"(?:0|[1-9][0-9]*)",re.ASCII)
_TOKEN=re.compile(rb"[A-Za-z_$][A-Za-z0-9_$]*|[0-9]+|\+\+|\+=|-=|\*=|[()+\-*=<>{}\[\]:;,.]")
_DIRECTIVE=re.compile(rb"(?:@ts-(?:check|nocheck|ignore|expect-error)\b|@jsx(?:frag|importsource|runtime)?\b|source(?:Mapping)?URL\s*=|^///\s*<)",re.IGNORECASE)
_FORBIDDEN=frozenset("arguments eval await break case catch class const continue debugger default delete do else enum export extends false finally for function if implements import in instanceof interface let new null package private protected public return static super switch this throw true try typeof var void while with yield NaN Infinity undefined".split())
_FIELDS={
    "name":("text",),"type":("kind",),"function":("name","exported","params","result","body"),
    "parameter":("name","type"),"let":("decl","name","type","init"),"return":("value",),
    "assign":("target","op","value"),"for":("init","test","step","body"),
    "postfix":("op","target"),"number":("text",),"binary":("op","left","right"),
    "index":("array","index"),"length":("array",),"call":("callee","args"),"group":("value",),
}
_EXPR=frozenset(("name","number","binary","index","length","call","group"))
_STMT=frozenset(("let","return","assign","for"))


def _protocol(condition,message):
    if not condition: raise FrontendUnavailable(message)


def _need(condition,message):
    if not condition: raise UnsupportedSource(message)


def _object(pairs):
    result={}
    for key,value in pairs:
        _protocol(key not in result,"TypeScript data parser returned duplicate fields")
        result[key]=value
    return result


def _constant(_):
    raise FrontendUnavailable("TypeScript data parser returned a non-JSON number")


def _reason(data):
    reason=data.get("reason")
    _protocol(type(reason) is str and 1<=len(reason)<=200 and all(32<=ord(c)<=126 for c in reason),
              "invalid TypeScript data parser diagnostic")
    return reason


def _tokens(raw):
    """Account for every nontrivia byte in the deliberately small syntax."""
    result=[];i=0
    while i<len(raw):
        if raw[i] in (9,10,32):
            i+=1;continue
        if raw.startswith(b"//",i):
            end=raw.find(b"\n",i);end=len(raw) if end<0 else end
            _protocol(not _DIRECTIVE.search(raw[i:end]),"source directives outside TypeScript data profile")
            i=end;continue
        if raw.startswith(b"/*",i):
            end=raw.find(b"*/",i+2)
            _protocol(end>=0,"unterminated source comment")
            _protocol(not _DIRECTIVE.search(raw[i:end+2]),"source directives outside TypeScript data profile")
            i=end+2;continue
        match=_TOKEN.match(raw,i)
        _protocol(match is not None,"unaccounted source token in TypeScript data profile")
        result.append((match.group().decode("ascii"),i,match.end()));i=match.end()
    return result


class _Syntax:
    def __init__(self,raw):
        self.raw=raw;self.tokens=_tokens(raw);self.count=0
        self.starts={start:i for i,(_,start,_) in enumerate(self.tokens)}
        self.ends={end:i+1 for i,(_,_,end) in enumerate(self.tokens)}

    def interval(self,node):
        span=node.get("span")
        _protocol(type(span) is list and len(span)==2 and all(type(n) is int for n in span)
                  and 0<=span[0]<span[1]<=len(self.raw),"invalid neutral source span")
        start=self.starts.get(span[0]);end=self.ends.get(span[1])
        _protocol(start is not None and end is not None and start<end,"span does not match raw tokens")
        return start,end

    def whole(self,functions):
        _protocol(type(functions) is list and 1<=len(functions)<=16,"invalid neutral function list")
        cursor=0
        for fn in functions:
            start,end=self.visit(fn,1,{"function"})
            _protocol(start==cursor,"unaccounted or overlapping top-level source tokens")
            cursor=end
        _protocol(cursor==len(self.tokens),"unaccounted top-level source tokens")

    def consume(self,interval,parts):
        cursor,end=interval
        for part in parts:
            if type(part) is tuple:
                _protocol(part[0]==cursor and part[1]<=end,"neutral child span not in lexical order")
                cursor=part[1]
            else:
                _protocol(type(part) is str and cursor<end and self.tokens[cursor][0]==part,
                          "neutral syntax disagrees with raw token")
                cursor+=1
        _protocol(cursor==end,"unaccounted raw tokens in neutral node")

    def visit(self,node,depth,allowed):
        self.count+=1
        _protocol(self.count<=4096 and depth<=32,"neutral AST exceeds proof limits")
        _protocol(type(node) is dict and type(node.get("tag")) is str and node["tag"] in allowed,
                  "unknown neutral TypeScript node")
        tag=node["tag"]
        _protocol(set(node)=={"tag","span",*_FIELDS[tag]},"unexpected neutral node fields")
        interval=self.interval(node);start,end=interval
        raw=self.raw[node["span"][0]:node["span"][1]]

        def child(value,kinds):return self.visit(value,depth+1,kinds)
        def name(key):return child(node[key],{"name"})
        def expression(key):return child(node[key],_EXPR)
        def statements(items):
            _protocol(type(items) is list,"invalid neutral statement list")
            parts=[child(item,_STMT) for item in items]
            for previous,current in zip(parts,parts[1:]):
                previous_token=self.tokens[previous[1]-1];current_token=self.tokens[current[0]]
                _protocol(previous_token[0] in (";","}") or b"\n" in self.raw[previous_token[2]:current_token[1]],
                          "missing TypeScript statement boundary")
            return parts
        def comma_list(items,kinds):
            _protocol(type(items) is list and len(items)<=4,"invalid neutral argument or parameter list")
            parts=[]
            for item in items:
                if parts:parts.append(",")
                parts.append(child(item,kinds))
            if parts and parts[-1][1]<end and self.tokens[parts[-1][1]][0]==",":parts.append(",")
            return parts
        def optional_semicolon(parts):
            return parts+([";"] if self.tokens[end-1][0]==";" else [])
        if tag=="name":
            text=node["text"]
            _protocol(type(text) is str and _IDENTIFIER.fullmatch(text) and raw==text.encode("ascii"),"invalid neutral identifier spelling")
            parts=[text]
        elif tag=="number":
            text=node["text"]
            _protocol(type(text) is str and len(text)<=10 and _NUMBER.fullmatch(text)
                      and int(text)<=2147483647 and raw==text.encode("ascii"),"invalid neutral decimal literal")
            parts=[text]
        elif tag=="type":
            if node["kind"]=="number":
                _protocol(raw==b"number","invalid number annotation");parts=["number"]
            else:
                _protocol(node["kind"]=="readonly-number-array" and re.fullmatch(rb"readonly[ \t\n]+number[ \t\n]*\[[ \t\n]*\]",raw),
                          "invalid readonly array annotation")
                parts=["readonly","number","[","]"]
        elif tag=="function":
            _protocol(type(node["exported"]) is bool,"invalid neutral export flag")
            parts=(["export"] if node["exported"] else [])+["function",name("name"),"("]
            parts+=comma_list(node["params"],{"parameter"})+[")",":",child(node["result"],{"type"}),"{"]
            parts+=statements(node["body"])+["}"]
        elif tag=="parameter":
            parts=[name("name"),":",child(node["type"],{"type"})]
        elif tag=="let":
            _protocol(node["decl"] in ("let","const"),"invalid neutral declaration kind")
            parts=[node["decl"],name("name")]
            if node["type"] is not None:parts+= [":",child(node["type"],{"type"})]
            parts=optional_semicolon(parts+["=",expression("init")])
        elif tag=="return":
            value=expression("value")
            _protocol(b"\n" not in self.raw[self.tokens[start][2]:self.tokens[value[0]][1]],"line terminator after return")
            parts=optional_semicolon(["return",value])
        elif tag=="assign":
            _protocol(node["op"] in ("=","+=","-=","*="),"invalid assignment operator")
            parts=optional_semicolon([name("target"),node["op"],expression("value")])
        elif tag=="for":
            init=child(node["init"],{"let"})
            _protocol(self.tokens[init[1]-1][0]!=";","invalid loop initializer span")
            parts=["for","(",init,";",expression("test"),";",child(node["step"],{"postfix"}),")","{"]
            parts+=statements(node["body"])+["}"]
        elif tag=="postfix":
            _protocol(node["op"]=="++","invalid postfix operator")
            target=name("target")
            _protocol(target[1]<end and b"\n" not in self.raw[self.tokens[target[1]-1][2]:self.tokens[target[1]][1]],
                      "line terminator before postfix operator")
            parts=[target,"++"]
        elif tag=="binary":
            op=node["op"]
            _protocol(op in ("+","-","*","<"),"invalid binary operator")
            left,right=expression("left"),expression("right")
            precedence={"<":0,"+":1,"-":1,"*":2}
            if node["left"]["tag"]=="binary":
                _protocol(precedence[node["left"]["op"]]>=precedence[op],"neutral left binary precedence differs from source")
            if node["right"]["tag"]=="binary":
                _protocol(precedence[node["right"]["op"]]>precedence[op],"neutral right binary associativity differs from source")
            parts=[left,op,right]
        elif tag=="index":parts=[name("array"),"[",expression("index"),"]"]
        elif tag=="length":parts=[name("array"),".","length"]
        elif tag=="call":parts=[name("callee"),"("]+comma_list(node["args"],_EXPR)+[")"]
        else:parts=["(",expression("value"),")"]  # group
        self.consume(interval,parts)
        return interval


def _name(node):
    text=node["text"]
    _need(text not in _FORBIDDEN,"forbidden TypeScript strict-mode binding")
    return text


def _kind(node):
    return I32 if node["kind"]=="number" else VectorT(I32)


class _Lower:
    def __init__(self,functions,selector):
        names=[_name(fn["name"]) for fn in functions]
        _need(len(set(names))==len(names),"duplicate TypeScript function binding")
        exports=[i for i,fn in enumerate(functions) if fn["exported"]]
        _need(len(exports)==1 and names[exports[0]]==selector and selector!="then","exact non-then named export required")
        self.root=exports[0];self.names={n:i for i,n in enumerate(names)}
        self.functions=functions
        self.signatures=[tuple(_kind(p["type"]) for p in fn["params"]) for fn in functions]

    def lower(self):
        return Program(tuple(self.function(i,fn) for i,fn in enumerate(self.functions)),self.root)

    def function(self,index,fn):
        signature=self.signatures[index]
        _need(_kind(fn["result"]) is I32,"TypeScript function result must be number")
        vector=index==self.root and signature==(VectorT(I32),)
        _need(vector or all(t is I32 for t in signature),"unsupported TypeScript function parameter shape")
        parameters=[_name(p["name"]) for p in fn["params"]]
        body=fn["body"]
        _need(bool(body) and body[-1]["tag"]=="return","one final TypeScript return is required")
        # Reject shadowing of functions, any future local binding, and reuse of
        # a loop index anywhere in the function, before resolving expressions.
        locals_=list(parameters)
        for stmt in body[:-1]:
            if stmt["tag"]=="let":locals_.append(_name(stmt["name"]))
            elif stmt["tag"]=="for":locals_.append(_name(stmt["init"]["name"]))
            else:raise UnsupportedSource("unsupported TypeScript function statement")
        _need(len(set(locals_))==len(locals_) and not set(locals_)&self.names.keys(),"duplicate or shadowed lexical binding")
        bindings={name:(Ref(slot),kind,False) for slot,(name,kind) in enumerate(zip(parameters,signature,strict=True))}
        steps=[];slot=len(parameters)
        for stmt in body[:-1]:
            if stmt["tag"]=="let":
                _need(stmt["type"] is None or _kind(stmt["type"]) is I32,"local declarations require numbers")
                value=self.expression(stmt["init"],bindings,None)
                name=_name(stmt["name"]);mutable=stmt["decl"]=="let"
            else:
                _need(vector,"only the readonly vector root may contain a fold")
                name,value=self.fold(stmt,parameters[0],bindings,slot)
                mutable=True
            steps.append(value);bindings[name]=(Ref(slot),I32,mutable);slot+=1
        value=self.expression(body[-1]["value"],bindings,None)
        for step in reversed(steps):value=Let(step,value)
        return Function(signature,I32,value)

    def fold(self,stmt,array,bindings,slot):
        init,test,step=stmt["init"],stmt["test"],stmt["step"]
        index=_name(init["name"])
        _need(init["decl"]=="let" and (init["type"] is None or _kind(init["type"]) is I32)
              and init["init"]["tag"]=="number" and init["init"]["text"]=="0","fold requires fresh index zero")
        _need(test["tag"]=="binary" and test["op"]=="<" and test["left"]["tag"]=="name"
              and _name(test["left"])==index and test["right"]["tag"]=="length"
              and _name(test["right"]["array"])==array and _name(step["target"])==index,
              "fold must advance the same index over the unchanged array length")
        _need(len(stmt["body"])==1 and stmt["body"][0]["tag"]=="assign","fold body requires one assignment")
        update=stmt["body"][0];acc=_name(update["target"])
        _need(acc in bindings and bindings[acc][1] is I32 and bindings[acc][2],"fold accumulator must be a mutable number local")
        old=bindings[acc][0];inner={**bindings,acc:(Ref(slot),I32,True)}
        body=self.expression(update["value"],inner,(array,index,Ref(slot+1)))
        if update["op"]!="=":body=I32Binary(update["op"][0],Ref(slot),body)
        return acc,Fold(bindings[array][0],old,body)

    def expression(self,node,bindings,element):
        tag=node["tag"]
        if tag=="number":return Lit(int(node["text"]))
        if tag=="name":
            name=_name(node)
            _need(name in bindings and bindings[name][1] is I32,"unknown, unassigned or non-scalar binding")
            return bindings[name][0]
        if tag=="group":return self.expression(node["value"],bindings,element)
        if tag=="binary":
            _need(node["op"] in ("+","-","*"),"comparison only allowed in exact fold guard")
            return I32Binary(node["op"],self.expression(node["left"],bindings,element),self.expression(node["right"],bindings,element))
        if tag=="call":
            callee=_name(node["callee"])
            _need(callee in self.names and self.names[callee]!=self.root,"unknown or recursive helper call")
            index=self.names[callee]
            _need(self.signatures[index]==(I32,)*len(node["args"]),"helper arity or scalar type mismatch")
            return Call(index,tuple(self.expression(arg,bindings,element) for arg in node["args"]))
        if tag=="index":
            _need(element is not None and _name(node["array"])==element[0] and node["index"]["tag"]=="name"
                  and _name(node["index"])==element[1],"only exact current element is readable inside the fold")
            return element[2]
        raise UnsupportedSource("array length only allowed in exact fold guard")


def decode_ts_data_response(observation,raw,selector,domain):
    """Fail closed on frontend disagreements before independent typed proof."""
    _protocol(type(observation) is Observation and observation.error is None and type(observation.exit_code) is int
              and observation.exit_code==0 and type(observation.stderr) is bytes and not observation.stderr
              and type(observation.stdout) is bytes,"TypeScript data parser did not run cleanly")
    output=observation.stdout
    _protocol(2<=len(output)<=MAX_RESPONSE_BYTES and output.startswith(b"{") and output.endswith(b"}\n")
              and output.count(b"\n")==1 and b"\r" not in output,"invalid TypeScript data protocol framing")
    try:data=json.loads(output.decode("utf-8"),object_pairs_hook=_object,parse_constant=_constant)
    except (UnicodeError,ValueError,RecursionError) as error:
        raise FrontendUnavailable("invalid TypeScript data JSON") from error
    _protocol(type(data) is dict and data.get("profile")==PROFILE,"incorrect TypeScript data protocol profile")
    if data.get("status")=="not_run" and set(data)=={"status","profile","reason"}:
        raise FrontendUnavailable(_reason(data))
    _protocol(data.get("parser_version")==PARSER_PIN,"expected pinned TypeScript data parser")
    _protocol(type(raw) is bytes and len(raw)<=MAX_SOURCE_BYTES and type(data.get("source_bytes")) is int
              and data["source_bytes"]==len(raw) and data.get("source_sha256")==sha256(raw).hexdigest(),
              "TypeScript data source snapshot differs from parser record")
    fields={"status","parser_version","profile","source_sha256","source_bytes"}
    if data.get("status")=="unsupported" and set(data)==fields|{"reason"}:
        raise UnsupportedSource(_reason(data))
    _protocol(data.get("status")=="admitted" and set(data)==fields|{"functions"},"invalid TypeScript data protocol object")
    _need(0<len(raw)<=MAX_SOURCE_BYTES and all(b in (9,10) or 32<=b<=126 for b in raw),"bounded ASCII/LF TypeScript source required")
    _need(type(selector) is str and _IDENTIFIER.fullmatch(selector) and selector not in _FORBIDDEN and selector!="then",
          "exact safe TypeScript function selector required")
    _Syntax(raw).whole(data["functions"])
    program=_Lower(data["functions"],selector).lower()
    check_ts_data(program,domain)
    return program
