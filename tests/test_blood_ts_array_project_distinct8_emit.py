"""Pure contracts for the opt-in fixed distinct backend; no Blood execution."""
from dataclasses import FrozenInstanceError
import hashlib
import unittest
from unittest.mock import patch

from blood_anything import blood_ts_array_project_distinct8_emit as backend
from blood_anything import blood_ts_array_project_emit as reference
from blood_anything.blood_ts_array_project_v2_emit import emit_blood_ts_array_project_v2
from blood_anything.data_ir import (
    BOOL, Call, Function, I32, IsEmpty, Let, MembershipFilter, Program, Ref,
    StableDistinct, TsArrayDomain, Unsupported, VecConcat, VectorT,
    check_ts_array_project,
)
from test_blood_ts_array_project_native import DOMAIN, GENERATED_PIN, PLAN

V = VectorT(I32)
SMALL = TsArrayDomain(1, 1, 9999)
BACKEND = "blood/array-distinct-linear8-bitmap157/v1"
OPTIMIZED_PIN = "551d143b7374da61022632e03310cfaf473f7e91a592ec880775ac6f61289adf"


def digest(source):
    return hashlib.sha256(source.encode("ascii")).hexdigest()


def one(body, arity=1):
    return Program((Function((V,) * arity, V, body),), 0)


def multiple_calls():
    distinct = Function((V,), V, StableDistinct(Ref(0)))
    root = Function((V,V), V, Let(Call(0,(Ref(0),)),
                                  VecConcat(Ref(2),Call(0,(Ref(1),)))))
    return Program((distinct,root),1)


class Distinct8EmitterTests(unittest.TestCase):
    def emit(self, program, domain):
        self.assertTrue(callable(getattr(backend,"emit_blood_ts_array_project_distinct8",None)),
                        "explicit distinct8 backend missing")
        return backend.emit_blood_ts_array_project_distinct8(program,domain)

    def test_exact_opt_in_source_metadata_legacy_v1_v2_unchanged(self):
        old=reference.emit_blood_ts_array_project(PLAN,DOMAIN)
        self.assertEqual((len(old.encode("ascii")),digest(old)),(4541,GENERATED_PIN))
        self.assertEqual(emit_blood_ts_array_project_v2(PLAN,DOMAIN),old)
        value=self.emit(PLAN,DOMAIN)
        self.assertEqual(value.backend_id,BACKEND)
        self.assertEqual(value.target_compiler_version,"0.0.28")
        self.assertEqual(value.target_compiler_commit,"c3b7430d145ebedb7248e0b92a86780d14c8c211")
        self.assertEqual(value.domain,(2,32,9999))
        self.assertEqual(value.reference_source_sha256,GENERATED_PIN)
        self.assertEqual((len(value.source.encode("ascii")),digest(value.source)),(5035,OPTIMIZED_PIN))
        self.assertEqual(value.source_sha256,OPTIMIZED_PIN)
        c=value.certificate
        self.assertEqual(c.reference,check_ts_array_project(PLAN,DOMAIN))
        self.assertEqual((c.expanded_distinct_evaluations,c.max_work,c.max_materialized_cells,
                          c.max_result_cells,c.max_output_bytes),(1,21208,2593,65,358))
        old_decl=reference._DISTINCT.strip("\n")+"\n\n"
        self.assertEqual(old.count(old_decl),1)
        lo=old.index(old_decl)
        changed=value.source[lo:lo+767]
        self.assertEqual(digest(changed),"6dec2d0cd5eeac766d0ef229f976e6a97e9acd6cc264e1873cbbfa5771e5d347")
        self.assertEqual(value.source[:lo],old[:lo])
        self.assertEqual(value.source[lo+767:],old[lo+len(old_decl):])
        self.assertEqual(self.emit(PLAN,DOMAIN),value)
        self.assertEqual(reference.emit_blood_ts_array_project(PLAN,DOMAIN),old)
        self.assertEqual(emit_blood_ts_array_project_v2(PLAN,DOMAIN),old)

    def test_expanded_distinct_count_counts_same_node_and_calls_not_alias_use(self):
        d=StableDistinct(Ref(0))
        callee=Function((V,),V,d)
        cases=(
            (one(d),1),
            (one(VecConcat(d,d)),2),
            (one(Let(d,VecConcat(Ref(1),Ref(1)))),1),
            (Program((callee,Function((V,),V,VecConcat(Call(0,(Ref(0),)),Call(0,(Ref(0),))))),1),2),
            (Program((callee,Function((V,),V,Let(Call(0,(Ref(0),)),VecConcat(Ref(1),Ref(1))))),1),1),
            (Program((callee,Function((V,),V,Call(0,(d,)))),1),2),
            (one(Let(d,VecConcat(Ref(0),Ref(0)))),1),
            (one(MembershipFilter(d,d,False)),2),
        )
        for program,n in cases:
            with self.subTest(n=n,program=program):
                old=check_ts_array_project(program,SMALL)
                value=self.emit(program,SMALL)
                c=value.certificate
                self.assertEqual(c.reference,old)
                self.assertEqual(c.expanded_distinct_evaluations,n)
                self.assertEqual(c.max_work,old.max_work+4096*n)
                self.assertEqual(c.max_materialized_cells,old.max_materialized_cells+512*n)
                self.assertEqual((c.max_result_cells,c.max_output_bytes),
                                 (old.max_result_cells,old.max_output_bytes))
                self.assertEqual(value.source.count("priv fn m1_distinct("),1)
        actual=self.emit(multiple_calls(),DOMAIN)
        self.assertEqual(actual.certificate.expanded_distinct_evaluations,2)
        self.assertEqual(actual.source.count("f0(p0)?"),1)
        self.assertEqual(actual.source.count("f0(p1)?"),1)

    def test_six_nested_pass_seven_refuse_on_backend_budget_without_render(self):
        body=Ref(0)
        for _ in range(6):
            body=StableDistinct(body)
        six=one(body)
        seven=one(StableDistinct(body))
        c6=check_ts_array_project(six,SMALL)
        c7=check_ts_array_project(seven,SMALL)
        self.assertEqual((c6.max_work,c6.max_materialized_cells),(509,472))
        self.assertEqual((c7.max_work,c7.max_materialized_cells),(592,549))
        accepted=self.emit(six,SMALL)
        self.assertEqual((accepted.certificate.expanded_distinct_evaluations,
                          accepted.certificate.max_work,accepted.certificate.max_materialized_cells),
                         (6,25085,3544))
        legacy=reference.emit_blood_ts_array_project(seven,SMALL)
        self.assertIn("priv fn m1_distinct(",legacy)
        with patch.object(reference,"emit_blood_ts_array_project",
                          side_effect=AssertionError("must not render overbudget")):
            with self.assertRaisesRegex(Unsupported,"optimized distinct resource"):
                self.emit(seven,SMALL)

    def test_ineligible_bool_no_distinct_bad_graph_and_forged_domains_fail_closed(self):
        no_distinct=one(VecConcat(Ref(0),Ref(0)))
        self.assertIn("priv fn m1_concat(",reference.emit_blood_ts_array_project(no_distinct,SMALL))
        with self.assertRaisesRegex(Unsupported,"no distinct"):
            self.emit(no_distinct,SMALL)
        bool_root=Program((Function((V,),BOOL,IsEmpty(StableDistinct(Ref(0)))),),0)
        baseline=emit_blood_ts_array_project_v2(bool_root,SMALL)
        with self.assertRaises(Unsupported):
            self.emit(bool_root,SMALL)
        self.assertEqual(emit_blood_ts_array_project_v2(bool_root,SMALL),baseline)
        d=one(StableDistinct(Ref(0)))
        for program,domain in (
                (d,TsArrayDomain(True,1,9999)),(d,TsArrayDomain(1,True,9999)),
                (d,TsArrayDomain(1,1,True)),(d,TsArrayDomain(1,33,9999)),
                (d,TsArrayDomain(1,1,10000)),(d,TsArrayDomain(1,1,-1)),
                (d,TsArrayDomain(2,1,9999)),(d,(1,1,9999)),
                (one(StableDistinct(Ref(True))),SMALL),(one(Ref(0)),SMALL),
                (one(Call(0,(Ref(0),))),SMALL),
                (Program((Function((V,),V,StableDistinct(Ref(0))),
                          Function((V,),V,StableDistinct(Ref(0)))),0),SMALL),
                (one(StableDistinct(VecConcat(VecConcat(Ref(0),Ref(0)),Ref(0)))),
                 TsArrayDomain(1,32,9999)),
                (one(MembershipFilter(Ref(0),Ref(1),1),2),DOMAIN)):
            with self.subTest(program=program,domain=domain), self.assertRaises(Unsupported):
                self.emit(program,domain)

    def test_detached_domain_and_frozen_metadata(self):
        caller=TsArrayDomain(1,1,9999)
        actual_proof=getattr(backend,"_prove_ts_array_project",None)
        self.assertTrue(callable(actual_proof))
        def check_snapshot(program,snapshot):
            self.assertIsNot(snapshot,caller)
            self.assertEqual(snapshot,TsArrayDomain(1,1,9999))
            # Deliberately model mutation of the caller's frozen object by
            # same-process code. The backend must keep its own primitive copy.
            object.__setattr__(caller,"max_vector_length",33)
            return actual_proof(program,snapshot)
        with patch.object(backend,"_prove_ts_array_project",side_effect=check_snapshot):
            value=self.emit(one(StableDistinct(Ref(0))),caller)
        self.assertEqual(value.domain,(1,1,9999))
        self.assertIn("m1_parse_vector(argv, mut cursor, 1i32, 9999i32)",value.source)
        self.assertEqual(caller.max_vector_length,33)
        with self.assertRaises(FrozenInstanceError):
            value.source=""
        with self.assertRaises(FrozenInstanceError):
            value.certificate.max_work=0
        with self.assertRaises(FrozenInstanceError):
            value.certificate.reference.max_work=0

    def test_full_proof_precedes_reference_emission_and_template_mismatch_refused(self):
        program=one(StableDistinct(Ref(0)))
        with patch.object(reference,"emit_blood_ts_array_project",
                          side_effect=AssertionError("unproved rendering")):
            with self.assertRaises(Unsupported):
                self.emit(one(StableDistinct(Ref(2))),SMALL)
        old=reference.emit_blood_ts_array_project(program,SMALL)
        block=reference._DISTINCT.strip("\n")
        self.assertEqual(old.count(block),1)
        for altered in (old.replace(block,""),old.replace(block,block+block),
                        old.replace(block,block.replace("out.contains","out.other")),
                        old+ "priv fn m1_distinct(\n",old+"pub fn main()\n",
                        old.replace("\n"+block," "+block),old.replace(block+"\n",block+" ")):
            with patch.object(reference,"emit_blood_ts_array_project",return_value=altered):
                with self.assertRaisesRegex(Unsupported,"generated distinct declaration"):
                    self.emit(program,SMALL)


if __name__=="__main__":
    unittest.main()
