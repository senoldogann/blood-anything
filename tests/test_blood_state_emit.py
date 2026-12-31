"""Native ordered-output tests for proof-directed owned state lowering."""
import os
from itertools import product
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from blood_anything.data_ir import (
    ASCII, BOOL, I32, Bits, Call, Chars, Cond, Concat, Decimal, Digit, Fold, Function, Let, Lit,
    IsEmpty, Lookup, Map, MaxInt, Nonzero, Program, Project, Ref, Reverse, Rows, Select, TupleOf, TupleT,
    VecAppend, VecIndex, VecReplace, VectorT, Zip, Unsupported, check_state_cli,
)
from blood_anything.blood_state_emit import emit_blood_state
from blood_anything.blood_data_emit import emit_blood_data
from blood_anything.process_environment import blood_compiler_environment, runtime_environment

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

ORACLE='''import sys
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



class BloodStateEmitterTests(unittest.TestCase):
    def assert_native(self, program, domains, expected, malformed=(), source=None):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            (root/'package.blood').write_text('Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n')
            (root/'main.blood').write_text(emit_blood_state(program,domains))
            target=root/('migrant.exe' if os.name == 'nt' else 'migrant')
            built=subprocess.run([os.environ['BLOOD_ANYTHING_REAL_COMPILER'],'build','migrant.main','-o',str(target),'--offline'],cwd=root,env=blood_compiler_environment(),capture_output=True,check=False,timeout=90)
            self.assertEqual(built.returncode,0,(built.stdout,built.stderr))
            for args,gold in expected:
                with self.subTest(args=args):
                    if source is not None:
                        p=subprocess.run([sys.executable,'-I','-S','-B','-',*args],cwd=root,input=source.encode('ascii'),env=runtime_environment(),capture_output=True,timeout=5)
                        self.assertEqual((p.stdout,p.stderr,p.returncode),gold)
                    r=subprocess.run([str(target),*args],cwd=root,env=runtime_environment(),capture_output=True,timeout=5)
                    self.assertEqual((r.stdout,r.stderr,r.returncode),gold)
            for args in malformed:
                r=subprocess.run([str(target),*args],cwd=root,env=runtime_environment(),capture_output=True,timeout=5)
                self.assertEqual((r.stdout,r.stderr,r.returncode),(b'',b'outside declared integer transport\n',126))

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_full_authored_state_cli_cases(self):
        expected=[]
        for n,a,b in product(range(16),(False,True),(False,True)):
            chosen=[name for i,name in enumerate(('red','green','blue')) if n&(1<<i)]
            blocked=any(n&(1<<i) and flag for i,flag in enumerate((a,True,b)))
            output=("Selected:\n\n"+''.join("> "+row+"\n" for row in chosen)+"\n" if chosen else "")+("Blocked\n" if blocked else "Clear\n")
            expected.append(((str(n),str(int(a)),str(int(b))),(output.encode(),b'',int(blocked))))
        self.assert_native(PLAN,DOMAINS,expected,
                           [[],['16','1','1'],['1','true','0'],['1','0','2'],['1','0','1','0'],['-1','1','1'],['00000','0','0']],
                           ORACLE)

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_old_value_fold_and_lookup(self):
        traces=VectorT(ASCII); result=TupleT((traces,I32))
        base=Rows(ASCII,(Lit('original'),Lit('other')))
        f=Function((I32,),result,Let(base,
            Let(VecReplace(Ref(1), Lit(0), Lookup((('set',Lit('new')),('same',Lit('original'))),
                                                 Cond(Nonzero(Ref(0)),Lit('set'),Lit('same')))),
                Let(Rows(ASCII,(VecIndex(Ref(1),Lit(0)), VecIndex(Ref(2),Lit(0)))),
                    TupleOf((Fold(Ref(2),Ref(3),VecAppend(Ref(4),Concat(Lit('> '),Ref(5)))),Lit(0)))))))
        p=Program((f,),0)
        self.assert_native(p,((0,1),),[
            (('0000',),(b'original\noriginal\n> original\n> other\n',b'',0)),
            (('1',),(b'original\nnew\n> new\n> other\n',b'',0))])


    def test_deterministic_source_and_bounds(self):
        source = emit_blood_state(PLAN, DOMAINS)
        self.assertIn("namespace migrant", source)
        self.assertIn("lookup_value(", source)
        self.assertIn(".set(", source)
        self.assertIn(".push(move ", source)
        self.assertIn("std.sys.Stdio.write_out(output)?", source)
        self.assertEqual(source,emit_blood_state(PLAN,DOMAINS))
        self.assertLessEqual(check_state_cli(PLAN,DOMAINS).max_output_bytes,128)

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_decimal_and_empty_effect(self):
        result=TupleT((VectorT(ASCII),I32))
        f=Function((I32,),result,TupleOf((Rows(ASCII,(Decimal(Lit(-(2**31))),Decimal(Ref(0)),Lit(""))),Lit(8))))
        self.assert_native(Program((f,),0),((0,9999),),[(("0000",),(b"-2147483648\n0\n\n",b"",8)),(("9999",),(b"-2147483648\n9999\n\n",b"",8))])
        empty=Program((Function((),result,TupleOf((Rows(ASCII,()),Lit(5)))),),0)
        self.assert_native(empty,(),[((),(b"",b"",5))])

    def test_old_profile_does_not_emit_extended_ir(self):
        program = Program((Function((), ASCII, Decimal(Lit(2))),), 0)
        with self.assertRaises(Unsupported):
            emit_blood_data(program, ())

    def test_reject_unsafe_effect_or_index(self):
        trace=VectorT(ASCII); rt=TupleT((trace,I32))
        for expression in (TupleOf((Rows(ASCII,()),Lit(126))),
                           TupleOf((Rows(ASCII,(VecIndex(Rows(ASCII,(Lit('x'),)),Lit(1)),)),Lit(0)))):
            p=Program((Function((),rt,expression),),0)
            with self.assertRaises(Unsupported):
                emit_blood_state(p,())

if __name__=='__main__': unittest.main()
