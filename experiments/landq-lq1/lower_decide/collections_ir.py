"""Finite operators over the closed, already-validated LQ1 value algebra."""
import json

class RichRefusal(ValueError): pass

def fail(s): raise RichRefusal(s)

def values(v, tags=("t","l")):
    if type(v) is not list or not v or type(v[0]) is not str or v[0] not in tags or len(v)>33: fail("bounded typed collection required")
    return v[1:]

def key(v,depth=0):
    """Produce strict, hashable structural identities, without application callbacks."""
    if depth>32: fail("value depth")
    if type(v) in (str,int,bool,type(None)): return (type(v).__name__,v)
    if type(v) is not list or len(v)<1 or type(v[0]) is not str: fail("invalid typed value")
    tag=v[0]
    if tag=="r":
        if len(v)<2 or type(v[1]) is not str or len(v)>34: fail("bad record")
        return (tag,v[1],tuple(key(x,depth+1) for x in v[2:]))
    if tag=="e":
        if len(v)!=3 or not all(type(x) is str for x in v): fail("bad enum")
        return tuple(v)
    xs=values(v,("t","l","s","m"))
    if tag=="m":
        pairs=[]
        for p in xs:
            if type(p) is not list or len(p)!=2: fail("bad map pair")
            pairs.append((key(p[0],depth+1),key(p[1],depth+1)))
        if len({k for k,_ in pairs})!=len(pairs): fail("duplicate map key")
        return (tag,tuple(sorted(pairs)))
    keys=[key(x,depth+1) for x in xs]
    if tag=="s":
        if len(set(keys))!=len(keys): fail("duplicate set member")
        keys=sorted(keys)
    return (tag,tuple(keys))

def same(a,b): return key(a)==key(b)
def truth(v):
    if type(v) in (bool,int,str,type(None)): return bool(v)
    if type(v) is list and v and v[0] in ("t","l","s","m"): return bool(values(v,("t","l","s","m")))
    fail("condition cannot dispatch unknown truth protocol")

def make_set(xs):
    d={}
    for x in xs:
        d[key(x)]=x
        if len(d)>32: fail("set result exceeds bound")
    return ["s",*sorted(d.values(),key=lambda x:json.dumps(x,ensure_ascii=True,separators=(",",":")))]

def setop(op,a,b):
    left=values(a,("s",)); right=values(b,("s",))
    if op=="union": return make_set(left+right)
    keys={key(x) for x in right}
    if op not in ("intersect","difference"): fail("unknown set operator")
    return make_set(x for x in left if (key(x) in keys)==(op=="intersect"))

def lookup(m,k,default):
    xs=values(m,("m",)); key(m); wanted=key(k)
    for pair in xs:
        if key(pair[0])==wanted: return pair[1]
    return default

def index(seq,i):
    xs=values(seq)
    if type(i) is not int or not -len(xs)<=i<len(xs): fail("index out of range or non-integer")
    return xs[i]
