"""Synthetic regression for independent oracle row failure containment."""
from collections import Counter
import io
import subprocess
import threading
import unittest
from unittest.mock import patch

from oracle_rows import run_concurrently


class OracleRowsTests(unittest.TestCase):
    def test_middle_error_and_later_mismatch_are_separate_subtests(self):
        rows = list(range(6))
        for workers in (1, 4):
            with self.subTest(workers=workers):
                attempted, returned, asserted, later = [], [], [], []
                threads = set()
                active = 0
                lock = threading.Lock()

                def observe(row):
                    nonlocal active
                    with lock:
                        attempted.append(row)
                        threads.add(threading.current_thread())
                        active += 1
                    try:
                        if row == 1:
                            raise unittest.SkipTest("synthetic missing observation")
                        if row == 2:
                            raise subprocess.TimeoutExpired(["synthetic-row"], 5)
                        with lock:
                            returned.append(row)
                        return -1 if row == 4 else row
                    finally:
                        with lock:
                            active -= 1

                class Subject(unittest.TestCase):
                    def runTest(self):
                        for row, (actual, error) in zip(
                                rows, run_concurrently(observe, rows), strict=True):
                            with self.subTest(row=row):
                                if error is not None:
                                    raise error
                                self.assertEqual(actual, row)
                                asserted.append(row)
                        later.append("mutant-witness")

                with patch("oracle_rows.os.cpu_count", return_value=workers):
                    result = unittest.TextTestRunner(stream=io.StringIO()).run(Subject())
                self.assertFalse(result.wasSuccessful())
                self.assertEqual(Counter(attempted), Counter(rows))
                self.assertCountEqual(returned, [0, 3, 4, 5])
                self.assertEqual(asserted, [0, 3, 5])
                self.assertEqual(later, ["mutant-witness"])
                self.assertEqual(len(result.errors), 1)
                self.assertIn("row=2", str(result.errors[0][0]))
                self.assertIn("TimeoutExpired", result.errors[0][1])
                self.assertFalse(result.skipped)
                self.assertEqual(len(result.failures), 2)
                self.assertIn("row=1", str(result.failures[0][0]))
                self.assertIn("SkipTest: synthetic missing observation", result.failures[0][1])
                self.assertIn("unexpected skip", result.failures[0][1])
                self.assertIn("row=4", str(result.failures[1][0]))
                self.assertEqual(active, 0)
                self.assertTrue(all(not t.is_alive() for t in threads
                                    if t is not threading.current_thread()))

    def test_baseexception_propagates_and_running_workers_are_joined(self):
        class Stop(BaseException):
            pass

        rows = list(range(8))
        for workers in (1, 4):
            with self.subTest(workers=workers):
                threads = set()
                active = 0
                lock = threading.Lock()

                def observe(row):
                    nonlocal active
                    with lock:
                        threads.add(threading.current_thread())
                        active += 1
                    try:
                        if row == 2:
                            raise Stop("do not classify a control-flow exception")
                        return row
                    finally:
                        with lock:
                            active -= 1

                with patch("oracle_rows.os.cpu_count", return_value=workers):
                    with self.assertRaisesRegex(Stop, "do not classify"):
                        run_concurrently(observe, rows)
                self.assertEqual(active, 0)
                self.assertTrue(all(not t.is_alive() for t in threads
                                    if t is not threading.current_thread()))


if __name__ == "__main__":
    unittest.main()
