"""Authored neutral records independent of the TypeScript sidecar/parser."""

import copy
from hashlib import sha256
import json
import unittest

from blood_anything.evidence import Observation
from blood_anything.frontend import FrontendUnavailable
from blood_anything.python_source import UnsupportedSource
from blood_anything.typescript_data import TsDomain, decode_ts_data_response, predict_ts_data


PROFILE="typescript/bounded-data-function/v1"
SOURCE=b'''/** authored fixture */
export function sum(nums: readonly number[]): number {
  let total = 0;
  for (let i=0; i<nums.length; i++) { total += nums[i]; }
  return total;
}
'''
REJECTED=(UnsupportedSource,FrontendUnavailable)


class Fixture:
    def __init__(self,source):self.source=source

    def node(self,tag,raw,start=0,**fields):
        at=self.source.index(raw,start)
        return {"tag":tag,"span":[at,at+len(raw)],**fields}

    def name(self,raw,start=0):return self.node("name",raw,start,text=raw.decode())
    def number(self,raw,start=0):return self.node("number",raw,start,text=raw.decode())
    def kind(self,raw,start=0):return self.node("type",raw,start,kind="number" if raw==b"number" else "readonly-number-array")


def vector_fixture():
    s=SOURCE;f=Fixture(s)
    export=s.index(b"export");param=s.index(b"nums:");local=s.index(b"let total");loop=s.index(b"for (")
    test=s.index(b"i<nums.length");step=s.index(b"i++");update=s.index(b"total +=");ret=s.index(b"return total")
    n=f.node("let",b"let total = 0;",local,decl="let",name=f.name(b"total",local),type=None,init=f.number(b"0",local))
    initial=f.node("let",b"let i=0",loop,decl="let",name=f.name(b"i",loop),type=None,init=f.number(b"0",loop))
    length=f.node("length",b"nums.length",test,array=f.name(b"nums",test))
    guard=f.node("binary",b"i<nums.length",test,op="<",left=f.name(b"i",test),right=length)
    post=f.node("postfix",b"i++",step,op="++",target=f.name(b"i",step))
    element=f.node("index",b"nums[i]",update,array=f.name(b"nums",update),index=f.name(b"i]",update))
    # The identifier span excludes the following closing bracket.
    element["index"]["span"][1]-=1;element["index"]["text"]="i"
    change=f.node("assign",b"total += nums[i];",update,target=f.name(b"total",update),op="+=",value=element)
    fold=f.node("for",s[loop:s.index(b"}",loop)+1],loop,init=initial,test=guard,step=post,body=[change])
    terminal=f.node("return",b"return total;",ret,value=f.name(b"total",ret))
    parameter=f.node("parameter",b"nums: readonly number[]",param,name=f.name(b"nums",param),type=f.kind(b"readonly number[]",param))
    return f.node("function",s[export:s.rindex(b"}")+1],export,name=f.name(b"sum",export),exported=True,
                  params=[parameter],result=f.kind(b"number",s.index(b"):")+2),body=[n,fold,terminal])


def observation(raw,functions=None,**change):
    record={"status":"admitted","parser_version":"6.0.3","profile":PROFILE,
            "source_sha256":sha256(raw).hexdigest(),"source_bytes":len(raw),"functions":functions or [vector_fixture()]}
    record.update(change)
    return Observation(json.dumps(record,separators=(",",":")).encode()+b"\n",b"",0)


def scalar_fixture(param=b"x",initializer=None):
    local=b"" if initializer is None else b"let y = "+initializer+b"; "
    raw=b"export function f("+param+b": number): number { "+local+b"return "+param+b"; }\n"
    f=Fixture(raw);start=raw.index(b"(")+1;ret=raw.index(b"return ")
    parameter=f.node("parameter",param+b": number",start,name=f.name(param,start),type=f.kind(b"number",start))
    body=[]
    if local:
        at=raw.index(b"let y");init_at=raw.index(b"=",at)+1
        body.append(f.node("let",local.rstrip(),at,decl="let",name=f.name(b"y",at),type=None,init=f.name(initializer,init_at)))
    body.append(f.node("return",b"return "+param+b";",ret,value=f.name(param,ret+7)))
    fn=f.node("function",raw[:-1],name=f.name(b"f("),exported=True,params=[parameter],
              result=f.kind(b"number",raw.index(b"):")+2),body=body)
    fn["name"]["span"][1]-=1;fn["name"]["text"]="f"
    return raw,[fn]


class NeutralProofTests(unittest.TestCase):
    def test_authored_independent_vector_neutral(self):
        domain=TsDomain(None,9999,64)
        plan=decode_ts_data_response(observation(SOURCE),SOURCE,"sum",domain)
        self.assertEqual(predict_ts_data(plan,domain,("1","002","9999")),10002)
        self.assertEqual(predict_ts_data(plan,domain,()),0)

    def test_lexical_shape_and_raw_identity_refusals(self):
        domain=TsDomain(None,9999,64)
        def mutate(edit):
            tree=copy.deepcopy(vector_fixture());edit(tree)
            return observation(SOURCE,[tree])
        bad=(mutate(lambda f:f["body"][1]["test"].update(op="+")),
             mutate(lambda f:f["body"][1]["step"].update(op="--")),
             mutate(lambda f:f["body"][1]["body"][0]["value"]["index"].update(text="total")),
             mutate(lambda f:f["body"][0]["init"].update(text="1")),
             mutate(lambda f:f["body"][0].update(decl="const")),
             mutate(lambda f:f["body"].pop()),
             mutate(lambda f:f.update(span=[True,f["span"][1]])),
             mutate(lambda f:f["body"][1]["body"][0].update(tag="unknown")),
             observation(SOURCE,source_sha256="0"*64),observation(SOURCE,source_bytes=True))
        for obs in bad:
            with self.assertRaises(REJECTED):decode_ts_data_response(obs,SOURCE,"sum",domain)
        altered=SOURCE+b' sideEffect();\n'
        with self.assertRaises(REJECTED):decode_ts_data_response(observation(altered),altered,"sum",domain)

    def test_strict_module_bindings_self_and_forward_refs(self):
        for bad in (b"eval",b"arguments",b"await",b"yield",b"let",b"this"):
            raw,functions=scalar_fixture(bad)
            with self.subTest(bad=bad),self.assertRaises(REJECTED):
                decode_ts_data_response(observation(raw,functions),raw,"f",TsDomain(1,9))
        raw,functions=scalar_fixture(initializer=b"y")
        with self.assertRaises(REJECTED):decode_ts_data_response(observation(raw,functions),raw,"f",TsDomain(1,9))
        raw,functions=scalar_fixture()
        self.assertEqual(predict_ts_data(decode_ts_data_response(observation(raw,functions),raw,"f",TsDomain(1,9)),TsDomain(1,9),("9",)),9)

    def test_protocol_exact_framing_and_pinned_unavailable_status(self):
        domain=TsDomain(None,9,3);good=observation(SOURCE)
        for obs in (Observation(good.stdout[:-1],b"",0),Observation(good.stdout+b"\n",b"",0),
                    Observation(good.stdout,b"warning",0),Observation(good.stdout,b"",False),
                    Observation(good.stdout,b"",1),Observation(b'{"status":"admitted","status":"admitted"}\n',b"",0),
                    observation(SOURCE,parser_version="other")):
            with self.assertRaises(REJECTED):decode_ts_data_response(obs,SOURCE,"sum",domain)
        unavailable=Observation(json.dumps({"status":"not_run","profile":PROFILE,"reason":"missing pin"}).encode()+b"\n",b"",0)
        with self.assertRaises(FrontendUnavailable):decode_ts_data_response(unavailable,SOURCE,"sum",domain)

    def test_neutral_cannot_hide_missing_statement_boundary(self):
        raw,functions=scalar_fixture(initializer=b"x")
        # Same-width raw mutation preserves every later span; the missing
        # separator must still be rejected without trusting parser diagnostics.
        functions[0]["body"][0]["span"][1]-=1
        same_line=raw.replace(b"; return",b"  return")
        with self.assertRaises(REJECTED):
            decode_ts_data_response(observation(same_line,functions),same_line,"f",TsDomain(1,9))
        asi=raw.replace(b"; return",b"\n return")
        plan=decode_ts_data_response(observation(asi,functions),asi,"f",TsDomain(1,9))
        self.assertEqual(predict_ts_data(plan,TsDomain(1,9),("9",)),9)

    def test_neutral_cannot_hide_case_insensitive_directive(self):
        for prefix in (b"// @TS-IGNORE\n",b"/* @jsxRuntime automatic */\n",b"/* @jsxImportSource package */\n"):
            raw,functions=scalar_fixture()
            def shift(node):
                if type(node) is dict:
                    if "span" in node:node["span"]=[n+len(prefix) for n in node["span"]]
                    for k,v in node.items():
                        if k!="span":shift(v)
                elif type(node) is list:
                    for item in node:shift(item)
            shift(functions)
            changed=prefix+raw
            with self.subTest(prefix=prefix),self.assertRaises(REJECTED):
                decode_ts_data_response(observation(changed,functions),changed,"f",TsDomain(1,9))


if __name__=="__main__": unittest.main()
