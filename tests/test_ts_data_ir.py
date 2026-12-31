"""Independent bounded TypeScript-number and vector-domain proof tests."""

import unittest

from blood_anything.data_ir import (
    I32, BOOL, Call, Cond, Fold, Function, I32Binary, Let, Lit, Program, Ref,
    Rows, VectorT, TsDomain, Unsupported, check, check_ts_data, predict_ts_data,
    validate_ts_data_argv,
)


def unary_vector(body,seed=Lit(0)):
    return Program((Function((VectorT(I32),),I32,Fold(Ref(0),seed,body)),),0)


SUM=unary_vector(I32Binary("+",Ref(1),Ref(2)))
ROLL=unary_vector(I32Binary("+",I32Binary("*",Ref(1),Lit(2)),Ref(2)))
SQUARE=Program((Function((I32,),I32,I32Binary("*",Ref(0),Ref(0))),
                Function((VectorT(I32),),I32,Fold(Ref(0),Lit(0),I32Binary("+",Ref(1),Call(0,(Ref(2),)))))),1)


class TsDataProofTests(unittest.TestCase):
    def test_explicit_vector_domain_and_every_prefix(self):
        for program,domain,args,expected in (
            (SUM,TsDomain(None,9999,64),(),0),
            (SUM,TsDomain(None,9999,64),("9999",)*64,639936),
            (ROLL,TsDomain(None,7,16),("7",)*16,458745),
            (ROLL,TsDomain(None,7,16),("001","2"),4),
            (ROLL,TsDomain(None,7,16),("2","001"),5),
            (SQUARE,TsDomain(None,1000,64),("1000",)*64,64000000),
        ):
            with self.subTest(domain=domain,expected=expected):
                cert=check_ts_data(program,domain)
                self.assertEqual(predict_ts_data(program,domain,args),expected)
                self.assertGreaterEqual(cert.max_output_bytes,len(f'{{"schema":"i32","value":{expected}}}\n'))
                self.assertEqual(cert.max_result_cells,1)
        for program,domain in ((ROLL,TsDomain(None,7,64)),(SQUARE,TsDomain(None,9999,64))):
            with self.assertRaises(Unsupported):check_ts_data(program,domain)

    def test_full_proof_nonnegative_intermediate_not_just_result(self):
        negative_then_cancel=Program((Function((),I32,I32Binary("+",I32Binary("-",Lit(0),Lit(1)),Lit(1))),),0)
        self.assertGreater(check(negative_then_cancel,()).max_work,0)  # Existing signed-value contract unchanged.
        with self.assertRaises(Unsupported):check_ts_data(negative_then_cancel,TsDomain(0,0))
        dead_negative=unary_vector(Lit(-1))
        with self.assertRaises(Unsupported):check_ts_data(dead_negative,TsDomain(None,0,0))
        # A domain of zero iterations still checks the entire typed shape.
        with self.assertRaises(Unsupported):check_ts_data(unary_vector(Ref(99)),TsDomain(None,0,0))
        self.assertEqual(predict_ts_data(SUM,TsDomain(None,0,0),()),0)

    def test_profile_shape_and_old_transport_caps_not_broadened(self):
        scalar=Program((Function((I32,I32),I32,I32Binary("*",I32Binary("+",Ref(0),Lit(1)),Ref(1))),),0)
        self.assertEqual(predict_ts_data(scalar,TsDomain(2,9999),("9999","9999")),99990000)
        for program,domain in (
            (SUM,TsDomain(1,9999)),(scalar,TsDomain(None,9999,2)),
            (Program((Function((),I32,Cond(Lit(True),Lit(1),Lit(0))),),0),TsDomain(0,1)),
            (Program((Function((),BOOL,Lit(True)),),0),TsDomain(0,0)),
            (Program((Function((),I32,Fold(Rows(I32,(Lit(1),)),Lit(0),Ref(0))),),0),TsDomain(0,1)),
            (Program((Function((I32,)*5,I32,Ref(0)),),0),TsDomain(5,1)),
            (Program((Function((VectorT(I32),),I32,Lit(1)),Function((VectorT(I32),),I32,Call(0,(Ref(0),)))),1),TsDomain(None,1,1)),
        ):
            with self.subTest(program=program),self.assertRaises(Unsupported):check_ts_data(program,domain)
        with self.assertRaises(Unsupported):check(SUM,((0,9999),))

    def test_exact_int_domain_and_flat_transport(self):
        self.assertEqual(validate_ts_data_argv(SUM,TsDomain(None,5,3),("0001","5")),(1,5))
        for domain in (TsDomain(None,True,3),TsDomain(True,5),TsDomain(None,5,True),
                       TsDomain(None,10000,3),TsDomain(None,5,65),TsDomain(1,5,3),TsDomain(None,5)):
            with self.subTest(domain=domain),self.assertRaises(Unsupported):check_ts_data(SUM,domain)
        for argv in (("1",)*4,("6",),("00001",),("+1",),("-0",),("１",),("",),(" 1",),(1,),["1"]):
            with self.subTest(argv=argv),self.assertRaises(Unsupported):validate_ts_data_argv(SUM,TsDomain(None,5,3),argv)
        unsafe=unary_vector(I32Binary("-",Ref(1),Ref(2)))
        with self.assertRaises(Unsupported):validate_ts_data_argv(unsafe,TsDomain(None,5,3),())

    def test_private_case_callback_captures_only_the_proved_domain(self):
        from blood_anything.data_ir import _admit_ts_case_argv
        small=TsDomain(None,5,2);large=TsDomain(None,10,3)
        cert,validate_small=_admit_ts_case_argv(SUM,small)
        _,validate_large=_admit_ts_case_argv(SUM,large)
        self.assertEqual(cert,check_ts_data(SUM,small))
        self.assertEqual(validate_small(("0005",)),(5,))
        self.assertEqual(validate_large(("6","7","8")),(6,7,8))
        with self.assertRaises(Unsupported):validate_small(("6",))
        with self.assertRaises(Unsupported):validate_small(("1",)*3)
        with self.assertRaises(Unsupported):_admit_ts_case_argv(ROLL,TsDomain(None,7,64))
        # A detached caller cannot widen the already captured proof by
        # bypassing Python's frozen-dataclass assignment guard.
        object.__setattr__(small,"max_arg_value",9999)
        with self.assertRaises(Unsupported):validate_small(("6",))

    def test_direct_ir_cannot_invent_vector_aliases_or_vector_accumulator(self):
        bodies=(Let(Ref(0),Fold(Ref(1),Lit(0),Ref(2))),
                Let(Fold(Ref(0),Ref(0),Ref(1)),Lit(0)))
        for body in bodies:
            forged=Program((Function((VectorT(I32),),I32,body),),0)
            with self.subTest(body=body),self.assertRaises(Unsupported):
                check_ts_data(forged,TsDomain(None,5,3))


if __name__=="__main__": unittest.main()
