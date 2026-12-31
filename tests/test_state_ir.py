"""Scratch independent tests of typed state transforms and ordered CLI effects."""

from itertools import product
import subprocess
import sys
import unittest

from blood_anything.data_ir import (
    ASCII, BOOL, I32, Bits, Call, Chars, Cond, Concat, Digit, Fold, Function,
    IsEmpty, Let,Lit,Lookup,Map,MaxInt,Nonzero,Program,Project,Ref,Reverse,
    Rows,Select,TupleOf,TupleT,Unsupported,VecAppend,VecIndex,VecReplace,
    VectorT,Zip,check_state_cli,predict_state_cli,check,predict,
)

ROW=TupleT((I32,ASCII,I32))
TABLE=Rows(ROW,tuple(TupleOf(tuple(Lit(v) for v in row)) for row in
                    ((6,"red",0),(4,"green",1),(9,"blue",0))))
ROWS=VectorT(ROW)
TRACE=VectorT(ASCII)
RESULT=TupleT((TRACE,I32))
# Generic state transformer, with immutable row reconstruction at a proven
# dictionary-derived index. No source-specific lookup or mutable global alias.
UPDATE=Function((ROWS,ASCII,I32),ROWS,
    Let(Lookup((("first",Lit(0)),("last",Lit(2))),Ref(1)),
        Let(VecIndex(Ref(0),Ref(3)),
            VecReplace(Ref(0),Ref(3),TupleOf((Project(Ref(4),0),Project(Ref(4),1),Ref(2)))))))
RENDER=Function((ROWS,),RESULT,
    Let(Map(Ref(0),Project(Ref(1),2)),
        Let(Cond(IsEmpty(Ref(1)),Lit(0),MaxInt(Ref(1))),
            Let(Cond(IsEmpty(Ref(0)),Rows(ASCII,()),Rows(ASCII,(Lit("Selected:"),Lit("")))),
                Let(Fold(Ref(0),Ref(3),VecAppend(Ref(4),Concat(Lit("> "),Project(Ref(5),1)))),
                    Let(Cond(IsEmpty(Ref(0)),Ref(4),VecAppend(Ref(4),Lit(""))),
                        TupleOf((VecAppend(Ref(5),Cond(Nonzero(Ref(2)),Lit("Blocked"),Lit("Clear"))),
                                 Ref(2)))))))))
ROOT=Function((I32,I32,I32),RESULT,
    Let(TABLE,
        Let(Cond(Nonzero(Ref(1)),Call(0,(Ref(3),Lit("first"),Lit(1))),Ref(3)),
            Let(Cond(Nonzero(Ref(2)),Call(0,(Ref(4),Lit("last"),Lit(1))),Ref(4)),
                Call(1,(Map(Select(Zip(Chars(Reverse(Bits(Ref(0)))),Ref(5)),
                                  Nonzero(Digit(Project(Ref(6),0)))),
                            Project(Ref(6),1)),))))))
PLAN=Program((UPDATE,RENDER,ROOT),2)
DOMAINS=((0,15),(0,1),(0,1))

SOURCE='''import sys
n, first, last = map(int,sys.argv[1:])
rows = [(6,"red",0), (4,"green",1), (9,"blue",0)]
indices = {"first":0, "last":2}
def update(key, value):
    k = indices[key]
    a,b,c = rows[k]
    c = value
    rows[k] = (a,b,c)
if first: update("first",1)
if last: update("last",1)
selected = [row for bit,row in zip(format(n,"b")[::-1],rows) if int(bit)]
codes=[row[2] for row in selected]
status=max(codes) if codes else 0
if selected:
    print("Selected:")
    print("")
for row in selected: print("> %s" % row[1])
if selected: print("")
print("Blocked" if status else "Clear")
sys.exit(status)
'''


class StateTests(unittest.TestCase):
    def test_generic_state_update_order_and_exact_cli_effects(self):
        cert=check_state_cli(PLAN,DOMAINS)
        self.assertLessEqual(cert.max_output_bytes,128)
        for mask,first,last in product(range(16),(False,True),(False,True)):
            blocked=[((mask//(2**i))%2,flag) for i,flag in enumerate((first,True,last))]
            status=int(any(bit and flag for bit,flag in blocked))
            chosen=[name for i,name in enumerate(("red","green","blue")) if (mask//(2**i))%2]
            expected=((("Selected:\n\n"+''.join("> "+row+"\n" for row in chosen)+"\n") if chosen else "")
                      +("Blocked\n" if status else "Clear\n")).encode(),b"",status
            with self.subTest(mask=mask,first=first,last=last):
                got=predict_state_cli(PLAN,DOMAINS,(mask,int(first),int(last)))
                self.assertEqual(got,expected)
                p=subprocess.run([sys.executable,"-I","-S","-B","-",str(mask),str(int(first)),str(int(last))],
                          input=SOURCE.encode("ascii"),capture_output=True,env={'PATH':'','LC_ALL':'C'},
                          check=False,timeout=4)
                self.assertEqual((p.stdout,p.stderr,p.returncode),expected)
                self.assertLessEqual(len(got[0]),cert.max_output_bytes)

    def test_explicit_immutable_replacement_preserves_old_value(self):
        typ=VectorT(I32)
        f=Function((),TupleT((typ,typ)),Let(Rows(I32,(Lit(1),Lit(2))),
            TupleOf((Ref(0),VecReplace(Ref(0),Lit(1),Lit(9))))))
        p=Program((f,),0)
        self.assertEqual(predict(p,(),()),([1,2],[1,9]))

    def test_fold_zero_and_variable_length_preserve_final_state(self):
        p=Program((Function((I32,),TRACE,
                   Fold(Select(Rows(ASCII,(Lit("a"),Lit("b"))),Nonzero(Ref(0))),
                        Rows(ASCII,(Lit("start"),)),VecAppend(Ref(1),Ref(2)))),),0)
        self.assertEqual(predict(p,((0,1),),(0,)),["start"])
        self.assertEqual(predict(p,((0,1),),(1,)),["start","a","b"])
        # Exact alternatives propagate through a branch, avoiding a lookup
        # proof inferred from input examples.
        l=Program((Function((I32,),I32,
                   Let(Cond(Nonzero(Ref(0)),Lit("left"),Lit("right")),
                   Lookup((("left",Lit(4)),("right",Lit(7))),Ref(1)))),),0)
        self.assertEqual(predict(l,((0,1),),(0,)),7)
        self.assertEqual(predict(l,((0,1),),(1,)),4)

    def test_lookup_materialized_table_budget_includes_every_key_and_value(self):
        # The selected value alone is small, but a generic native lookup
        # materializes the entire table; proof must include all rows and keys.
        huge=Lookup(tuple((f"k{i}",Lit("a"*128)) for i in range(64)),Lit("k1"))
        p=Program((Function((),ASCII,huge),),0)
        with self.assertRaises(Unsupported):
            check(p,())

    def test_refusals_unknown_keys_indexes_type_width_and_effect_bound(self):
        typ=VectorT(I32)
        rows=Rows(I32,(Lit(1),Lit(2)))
        cases=(
            (I32,VecIndex(rows,Lit(2))),
            (I32,VecIndex(rows,Lit(-1))),
            (I32,VecIndex(Select(rows,Nonzero(Ref(0))),Lit(0))),
            (typ,VecReplace(rows,Lit(1),Lit("wrong"))),
            (I32,Lookup((("a",Lit(1)),("a",Lit(2))),Lit("a"))),
            (I32,Lookup((("a",Lit(1)),),Lit("b"))),
            (I32,Lookup((("0",Lit(1)),),Bits(Ref(0)))),
            (typ,VecAppend(Rows(I32,tuple(Lit(1) for _ in range(64))),Lit(1))),
            (typ,Fold(rows,rows,Lit(0))),
            (typ,Fold(Rows(I32,(Lit(1),Lit(2))),Rows(I32,tuple(Lit(1) for _ in range(63))),
                      VecAppend(Ref(1),Ref(2)))),
            (ASCII,Concat(Lit("x"*100),Lit("y"*40))),
        )
        for sort,expr in cases:
            with self.subTest(expr=expr),self.assertRaises(Unsupported):
                check(Program((Function((I32,),sort,expr),),0),((0,1),))
        for trace,status in ((Rows(ASCII,()),Lit(126)),(Rows(ASCII,(Lit("ok"),)),Lit(-1)),
                             (Rows(ASCII,tuple(Lit("x"*100) for _ in range(42))),Lit(0))):
            with self.assertRaises(Unsupported):
                check_state_cli(Program((Function((),RESULT,TupleOf((trace,status))),),0),())
        with self.assertRaises(Unsupported):
            predict_state_cli(PLAN,DOMAINS,(1,1,True))

if __name__=="__main__": unittest.main()
