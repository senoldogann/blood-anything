"""LQ1 value profile. Declared limits restrict transport and do not implement source constructors."""
from codec import Rule, dump
M="landq.core.model."; S="landq.core.settle."; R="landq.core.bisect."
ID=Rule(integer=(0,2**31-1))
RETRY=Rule(integer=(0,1_000_000))
WINDOW=Rule(integer=(0,4096))
MEMBERS=Rule(count=(1,12),content_bytes=3000)
PATH=Rule(text=64)
NAMES=Rule(count=(0,16),inner=PATH)
IDS=Rule(count=(0,16),inner=ID)
def bounds():
    b={(M+"Change","number"):ID,(M+"Change","files"):Rule(count=(0,4),inner=PATH),
       (S+"BatchResult","members"):MEMBERS,(S+"BatchResult","failed_tests"):Rule(count=(0,8)),
       (S+"BatchResult","named_files"):NAMES,(S+"QueueFacts","pre_red"):IDS,
       (S+"QueueFacts","lone_failures"):Rule(count=(0,8),inner=IDS),
       (S+"QueueFacts","infra_retries"):RETRY,(M+"SettlePolicy","max_infra_retries"):RETRY,
       (S+"Land","members"):MEMBERS,(S+"Split","ordered"):MEMBERS,(S+"Split","half"):Rule(integer=(0,12)),
       (S+"DropPreRed","dropped"):Rule(count=(1,12),inner=ID),(S+"DropPreRed","kept"):MEMBERS,
       (S+"SuspectMain","changes"):Rule(count=(0,28),inner=ID),
       (S+"Pause","number"):ID,(S+"Reject","number"):ID}
    for f in ("minimum","maximum","grow"): b[(M+"WindowPolicy",f)]=WINDOW
    return b

def actions_proof():
    """Conservative bounds in this new wire, not proof of source/target equivalence.
    A witness for an input member sequence must already satisfy the per-member-sum guard.
    Output membership/subset invariant is an assumption on the still-unverified lowering.
    """
    header=len(b'["LQ1","')+64+len(b'",')+len(b']\n')
    def aggregate(tag,child_bytes,n):
        return 2+len(dump(tag))+n+child_bytes
    def rec(q,fields):
        return (aggregate("r",len(dump(q))+sum(b for b,_ in fields),1+len(fields)),1+sum(c for _,c in fields))
    members=(aggregate("t",3000,12),1+12*(1+7+4))
    ids=(aggregate("t",10*12,12),13)
    suspects=(aggregate("s",10*28,28),29)
    string=(2+2*128,1)
    cells={}
    for name in ("Retry","HaltForInfra","WaitForMain","CheckMain"): cells[name]=rec(S+name,[])
    for name in ("Pause","Reject"): cells[name]=rec(S+name,[(10,1)])
    cells["Land"]=rec(S+"Land",[members]); cells["DropPreRed"]=rec(S+"DropPreRed",[ids,members])
    cells["SuspectMain"]=rec(S+"SuspectMain",[string,suspects])
    cells["Split"]=rec(S+"Split",[members,(2,1)])
    cells["JudgeFirstHalf"]=rec(R+"JudgeFirstHalf",[]); cells["LandHalf"]=rec(R+"LandHalf",[(5,1)])
    cells["blame_split"]=(aggregate("t",members[0]+2,2),1+members[1]+1)
    cells["window_after"]=(4,1); cells["keep_other_verdict"]=(5,1)
    return {k:{"bytes":header+b,"cells":c} for k,(b,c) in cells.items()}
