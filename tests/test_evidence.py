"""Independent contract tests for process observations (no compiler required)."""

from dataclasses import FrozenInstanceError, replace
import unittest

from blood_anything.evidence import Observation, compare_observations


class ProcessEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.gold = Observation(stdout=b"18\n", stderr=b"", exit_code=0)

    def test_exact_bytes_and_normal_exit_match(self):
        verdict = compare_observations(self.gold, self.gold, self.gold)
        self.assertEqual(verdict.status, "verified")
        self.assertEqual(verdict.mismatches, ())

    def test_equal_but_wrong_programs_do_not_validate_one_another(self):
        wrong = replace(self.gold, stdout=b"17\n")
        verdict = compare_observations(wrong, wrong, self.gold)
        self.assertEqual(verdict.status, "failed")
        self.assertEqual(set(verdict.mismatches), {"source.stdout", "target.stdout"})

    def test_difference_in_each_channel_is_reported_without_raw_contents(self):
        wrong = Observation(b"18", b"private fixture content", 1)
        verdict = compare_observations(self.gold, wrong, self.gold)
        self.assertEqual(verdict.status, "failed")
        self.assertEqual(set(verdict.mismatches), {"target.stdout", "target.stderr", "target.exit_code"})
        self.assertNotIn("private fixture content", repr(verdict))

    def test_binary_output_is_never_decoded_or_normalized(self):
        gold = replace(self.gold, stdout=b"\xff\x00\n")
        for changed in (b"\xff\x00\r\n", b"\xfe\x00\n", b"\xff\x00"):
            with self.subTest(changed=changed):
                verdict = compare_observations(gold, replace(gold, stdout=changed), gold)
                self.assertEqual((verdict.status, verdict.mismatches), ("failed", ("target.stdout",)))

    def test_expected_nonzero_program_exit_is_a_valid_observation(self):
        gold = Observation(b"", b"invalid number\n", 2)
        self.assertEqual(compare_observations(gold, gold, gold).status, "verified")

    def test_missing_source_or_target_cannot_pass_even_for_empty_output(self):
        empty = Observation(b"", b"", 0)
        for source, target in ((None, None), (empty, None), (None, empty)):
            with self.subTest(source=source, target=target):
                verdict = compare_observations(source, target, empty)
                self.assertEqual(verdict.status, "not_run")
                self.assertTrue(verdict.reason)

    def test_runner_error_is_not_an_observed_program_exit(self):
        for error in ("timeout", "compiler missing", "output limit", "local private path"):
            for rc in (None, 0):
                with self.subTest(error=error, rc=rc):
                    incomplete = Observation(b"18\n", b"", rc, error)
                    verdict = compare_observations(incomplete, incomplete, self.gold)
                    self.assertEqual(verdict.status, "not_run")
                    self.assertNotIn(error, repr(verdict))

    def test_incomplete_or_signaled_observations_do_not_count_as_behavior(self):
        for rc in (None, -15):
            incomplete = replace(self.gold, exit_code=rc)
            for source, target, expected in ((incomplete, self.gold, self.gold),
                                            (self.gold, incomplete, self.gold),
                                            (self.gold, self.gold, incomplete)):
                with self.subTest(rc=rc, source=source, target=target, expected=expected):
                    self.assertEqual(compare_observations(source, target, expected).status, "not_run")

    def test_record_is_immutable(self):
        with self.assertRaises(FrozenInstanceError):
            self.gold.stdout = b"changed"  # type: ignore[misc]
