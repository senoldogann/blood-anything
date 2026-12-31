"""Scratch independent tests of the immutable bounded pure-value IR."""
import json
import subprocess
import sys
import unittest

from blood_anything.data_ir import (
    ASCII, BOOL, I32, Bits, Call, Chars, Cond, Digit, Function, IsEmpty, Let,
    Lit, Map, MaxInt, Nonzero, Program, Project, Ref, Reverse, Rows, Select,
    TupleOf, TupleT, Unsupported, VectorT, Zip, check, predict,
)

# Irregular table deliberately uses repeated descriptions and signed scores.
# Its semantic meaning is unrelated to the inspected project's enforcement.
ROW = TupleT((ASCII, I32))
TABLE = Rows(ROW, tuple(TupleOf((Lit(n), Lit(v))) for n, v in
                       [('alpha', -7), ('same', 20), ('same', 9), ('omega', 30)]))
PAIRED = Zip(Chars(Reverse(Bits(Ref(0)))), TABLE)
DECODE = Function((I32,), VectorT(ROW), Map(
    Select(PAIRED, Nonzero(Digit(Project(Ref(1), 0)))),
    Project(Ref(1), 1)))
MESSAGES = Function((I32,), VectorT(ASCII), Map(
    Call(0,(Ref(0),)), Project(Ref(1),0)))
MAXIMUM = Function((I32,), I32, Let(
    Map(Call(0,(Ref(0),)), Project(Ref(1),1)),
    Cond(IsEmpty(Ref(1)),Lit(0),MaxInt(Ref(1)))))
MAIN = Function((I32,), TupleT((VectorT(ROW),VectorT(ASCII),I32)),
                TupleOf((Call(0,(Ref(0),)),Call(1,(Ref(0),)),Call(2,(Ref(0),)))))
PLAN = Program((DECODE, MESSAGES, MAXIMUM, MAIN), 3)


class SequenceTests(unittest.TestCase):
    def test_irrelevant_names_and_independent_actual_python(self):
        source = """import json,sys
def inspect_row(x):
    labels = [('alpha',-7),('same',20),('same',9),('omega',30)]
    rows = [r for bit,r in zip(format(x,'b')[::-1],labels) if int(bit)]
    return rows, [row[0] for row in rows], max(row[1] for row in rows) if rows else 0
print(json.dumps(inspect_row(int(sys.argv[1]))))
"""
        cert=check(PLAN,((0,127),))
        self.assertLessEqual(cert.max_result_cells,256)
        for n in range(128):
            # Independently select low-place bits using integer division.
            chosen=[(a,b) for i,(a,b) in enumerate(
                [('alpha',-7),('same',20),('same',9),('omega',30)]) if (n//(2**i))%2]
            expected=(chosen,[a for a,_ in chosen],max([b for _,b in chosen],default=0))
            with self.subTest(n=n):
                actual=predict(PLAN,((0,127),),(n,))
                self.assertEqual(actual,expected)
                p=subprocess.run([sys.executable,'-I','-S','-B','-',str(n)],
                   input=source.encode(),capture_output=True,env={'PATH':'','LC_ALL':'C'},
                   check=True,timeout=4)
                self.assertEqual(json.loads(p.stdout),json.loads(json.dumps(expected)))
                self.assertEqual(p.stderr,b'')

    def test_shortest_zip_and_empty_operations(self):
        pair=TupleT((I32,ASCII))
        for left,right,expected in (
            (Rows(I32,()),Rows(ASCII,(Lit('a'),)),[]),
            (Rows(I32,(Lit(1),)),Rows(ASCII,(Lit('a'),Lit('b'))),[(1,'a')]),
            (Rows(I32,(Lit(1),Lit(2))),Rows(ASCII,(Lit('a'),)),[(1,'a')])):
            program=Program((Function((),VectorT(pair),Zip(left,right)),),0)
            self.assertEqual(predict(program,(),()),expected)
        # Invalid digit values are never interpreted if the vector is empty;
        # but even an empty map must have a well-typed body (checked below).
        empty_map=Program((Function((),VectorT(I32),Map(Rows(ASCII,()),Digit(Ref(0)))),),0)
        self.assertEqual(predict(empty_map,(),()),[])

    def test_leading_zero_and_ascii_character_facts(self):
        function=Function((I32,),VectorT(I32),Map(Chars(Bits(Ref(0))),Digit(Ref(1))))
        plan=Program((function,),0)
        self.assertEqual(predict(plan,((0,64),),(0,)),[0])
        self.assertEqual(predict(plan,((0,64),),(64,)),[1,0,0,0,0,0,0])
        with self.assertRaises(Unsupported):
            check(plan,((-1,64),))

    def test_shape_and_semantics_error_paths(self):
        malformed=(
            (I32,MaxInt(Rows(I32,()))),
            (I32,Digit(Lit('1x'))),
            (I32,Digit(Lit('a'))),
            (I32,Digit(Lit('')), ),
            (ASCII,Lit('nonascii ☃')),
            (I32,Lit(True)),
            (I32,Lit(2**31)),
            (I32,Ref(True)),
            (I32,Project(TupleOf((Lit(1),)),True)),
            (I32,Project(TupleOf((Lit(1),)),1)),
            (VectorT(I32),Rows(I32,(Lit(True),))),
            (VectorT(I32),Map(Rows(I32,()),Digit(Ref(0)))),
            (VectorT(I32),Select(Rows(I32,()),Lit(1))),
            (I32,Cond(Lit(True),Lit(1),Lit(False))),
            (I32,Cond(Lit(True),Lit(1),Call(0,()))), # dead recursion
            (I32,Let(Rows(I32,()),Cond(IsEmpty(Rows(I32,(Lit(1),))),Lit(0),MaxInt(Ref(0))))),
            (VectorT(I32),Rows(I32,tuple(Lit(1) for _ in range(65)))),
        )
        for sort,expr in malformed:
            with self.subTest(expr=expr),self.assertRaises(Unsupported):
                check(Program((Function((),sort,expr),),0),())
        with self.assertRaises(Unsupported):
            check(Program((Function((),I32,Lit(1)),Function((),I32,Lit(2))),0),())
        with self.assertRaises(Unsupported):
            predict(PLAN,((0,127),),(128,))
        with self.assertRaises(Unsupported):
            predict(PLAN,((0,127),),(True,))

    def test_resource_proof_bounds_materialization(self):
        # Shape stays tiny while nested map creates 64 * 64 empty strings.
        scalar=Rows(ASCII,tuple(Lit('x') for _ in range(64)))
        expr=Map(scalar,scalar)
        p=Program((Function((),VectorT(VectorT(ASCII)),expr),),0)
        with self.assertRaises(Unsupported):
            check(p,())

    def test_nonempty_guard_only_refines_the_same_binding(self):
        f=Function((I32,),I32,Let(
            Select(Rows(I32,(Lit(-1),)),Nonzero(Ref(0))),
            Cond(IsEmpty(Ref(1)),Lit(999),MaxInt(Ref(1)))))
        p=Program((f,),0)
        self.assertEqual(predict(p,((0,1),),(0,)),999)
        self.assertEqual(predict(p,((0,1),),(1,)),-1)


if __name__=='__main__': unittest.main()
