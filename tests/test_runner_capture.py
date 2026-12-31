"""Bounded process observations using only small, authored local children."""

import contextlib
import errno
from hashlib import sha256
import os
import selectors
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli
from blood_anything.evidence import Observation, compare_observations, compare_source
from blood_anything.process_environment import runtime_environment


LIMIT = cli.CAPTURE_LIMIT
OVERFLOW = Observation(b"", b"", None, "captured output exceeds limit")


class RunnerCaptureTests(unittest.TestCase):
    def run_child(self, code, stdin=b"", timeout=3):
        return cli._run([sys.executable, "-I", "-S", "-B", "-c", code], Path.cwd(), stdin,
                        timeout=timeout, environment=runtime_environment())

    def assert_unavailable(self, observation, reason):
        self.assertEqual((observation.stdout, observation.stderr, observation.exit_code), (b"", b"", None))
        self.assertIn(reason, observation.error or "")
        gold = Observation(b"", b"", 0)
        self.assertEqual(compare_source(observation, gold).status, "not_run")
        self.assertEqual(compare_observations(observation, observation, gold).status, "not_run")

    def test_exact_independent_channel_caps_preserve_binary_bytes_and_exit(self):
        stdout = bytes(range(256)) * (LIMIT // 256)
        stderr = bytes(reversed(range(256))) * (LIMIT // 256)
        code = ("import sys; sys.stdout.buffer.write(bytes(range(256))*%d); sys.stdout.flush(); "
                "sys.stderr.buffer.write(bytes(reversed(range(256)))*%d); sys.stderr.flush(); sys.exit(7)"
                % (LIMIT // 256, LIMIT // 256))
        self.assertEqual(self.run_child(code), Observation(stdout, stderr, 7))

    def test_stdout_overflow_aborts_before_sleeping_child_deadline(self):
        # Old capture writes the excess to disk, then waits for the timeout.
        # A true cap rejects the overflow without waiting for normal exit.
        code = ("import sys,time; sys.stdout.buffer.write(b'x'*%d); sys.stdout.flush(); time.sleep(20)"
                % (LIMIT + 1))
        self.assertEqual(self.run_child(code, timeout=2), OVERFLOW)

    def test_stderr_overflow_aborts_before_sleeping_child_deadline(self):
        code = ("import sys,time; sys.stderr.buffer.write(b'y'*%d); sys.stderr.flush(); time.sleep(20)"
                % (LIMIT + 1))
        self.assertEqual(self.run_child(code, timeout=2), OVERFLOW)

    def test_both_channels_overflow_fail_without_partial_observation(self):
        code = ("import sys,threading; "
                "a=threading.Thread(target=sys.stdout.buffer.write,args=(b'a'*%d,)); "
                "b=threading.Thread(target=sys.stderr.buffer.write,args=(b'b'*%d,)); "
                "a.start();b.start();a.join();b.join()" % (2 * LIMIT, 2 * LIMIT))
        self.assertEqual(self.run_child(code), OVERFLOW)

    def test_output_is_not_spooled_to_temporary_disk_files(self):
        original = tempfile.TemporaryFile
        sizes = []
        @contextlib.contextmanager
        def tracked(*args, **kwargs):
            with original(*args, **kwargs) as stream:
                yield stream
                sizes.append(os.fstat(stream.fileno()).st_size)
        code = "import sys; sys.stdout.buffer.write(b'x'*%d)" % (2 * LIMIT)
        with patch.object(tempfile, "TemporaryFile", tracked):
            self.assertEqual(self.run_child(code), OVERFLOW)
        self.assertEqual(sizes, [], "capture must not create output spool files")

    def test_large_stdin_and_dual_output_drained_concurrently(self):
        data = bytes(range(256)) * 512  # exceeds a typical OS pipe buffer
        digest = sha256(data).hexdigest().encode("ascii")
        code = ("import sys,hashlib; sys.stdout.buffer.write(b'a'*%d); sys.stdout.flush(); "
                "sys.stderr.buffer.write(b'b'*%d); sys.stderr.flush(); "
                "sys.stdout.buffer.write(hashlib.sha256(sys.stdin.buffer.read()).hexdigest().encode('ascii'))"
                % (LIMIT - len(digest), LIMIT))
        self.assertEqual(self.run_child(code, data), Observation(b"a" * (LIMIT - len(digest)) + digest,
                                                                 b"b" * LIMIT, 0))

    def test_early_stdin_close_keeps_real_output_and_nonzero_exit(self):
        data = b"x" * (2 * LIMIT)
        code = "import os,sys; os.close(0); sys.stdout.buffer.write(b'complete'); sys.exit(9)"
        self.assertEqual(self.run_child(code, data), Observation(b"complete", b"", 9))

    def test_direct_process_exit_status_is_not_rewritten(self):
        self.assertEqual(self.run_child("import sys; sys.exit(5)"), Observation(b"", b"", 5))
        self.assertEqual(self.run_child("pass"), Observation(b"", b"", 0))

    @unittest.skipUnless(os.name == "posix", "requires POSIX signal exit semantics")
    def test_signalled_direct_process_preserves_negative_exit(self):
        observation = self.run_child("import os,signal; os.kill(os.getpid(),signal.SIGTERM)")
        self.assertEqual(observation, Observation(b"", b"", -signal.SIGTERM))
        self.assertEqual(compare_source(observation, Observation(b"", b"", 0)).status, "not_run")

    def test_deadline_is_not_reset_by_trickling_output(self):
        code = ("import time,sys; "
                "[(sys.stdout.buffer.write(b'x'),sys.stdout.flush(),time.sleep(0.2)) for _ in range(20)]")
        self.assert_unavailable(self.run_child(code, timeout=1), "timeout after 1 seconds")

    def test_closed_output_pipes_do_not_bypass_exit_deadline(self):
        self.assert_unavailable(self.run_child("import os,time;os.close(1);os.close(2);time.sleep(20)", timeout=1),
                                "timeout after 1 seconds")

    @unittest.skipUnless(os.name == "posix", "requires an owned POSIX process group")
    def test_descendant_holding_pipe_cannot_be_a_completed_observation(self):
        original_popen = subprocess.Popen
        original_kill = os.killpg
        processes = []
        def track(*args, **kwargs):
            self.assertTrue(kwargs.get("start_new_session"))
            p = original_popen(*args, **kwargs)
            processes.append(p)
            return p
        # The harmless descendant inherits stdout/stderr, writes nothing and
        # has a finite backup lifetime. Root process exits normally first.
        code = ("import subprocess,sys; subprocess.Popen([sys.executable,'-I','-S','-B','-c',"
                "'import time;time.sleep(10)']);sys.exit(0)")
        try:
            with patch.object(subprocess, "Popen", side_effect=track), patch.object(os, "killpg", wraps=original_kill) as kill:
                observation = self.run_child(code, timeout=1)
            self.assert_unavailable(observation, "timeout after 1 seconds")
            self.assertEqual(len(processes), 1)
            kill.assert_called_once_with(processes[0].pid, signal.SIGKILL)
            self.assertIsNotNone(processes[0].returncode, "direct child not reaped")
            self.assertTrue(all(s is not None and s.closed for s in
                                (processes[0].stdin, processes[0].stdout, processes[0].stderr)))
        finally:
            # Keep even the red legacy case from leaving this known fixture
            # group alive. Never signal an arbitrary group from untrusted text.
            if processes and ('kill' not in locals() or not kill.called):
                try:
                    original_kill(processes[0].pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                processes[0].wait(timeout=2)

    def test_start_failure_preserves_unavailable_contract(self):
        missing = str(Path.cwd() / "no-such-blood-capture-tool")
        self.assertFalse(Path(missing).exists())
        observation = cli._run([missing], Path.cwd(), environment=runtime_environment())
        self.assert_unavailable(observation, "process start failed")

    def test_nonblocking_setup_failure_aborts_and_closes_owned_pipes(self):
        original = subprocess.Popen
        processes = []
        def track(*args, **kwargs):
            p = original(*args, **kwargs)
            processes.append(p)
            return p
        with patch.object(subprocess, "Popen", side_effect=track), patch.object(
                os, "set_blocking", side_effect=OSError(errno.EIO, "synthetic pipe failure")) as setup:
            observation = self.run_child("pass")
        self.assertGreaterEqual(setup.call_count, 1, "bounded setup fault did not execute")
        self.assert_unavailable(observation, "pipe")
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].returncode)
        self.assertTrue(all(s is not None and s.closed for s in
                            (processes[0].stdin, processes[0].stdout, processes[0].stderr)))

    @unittest.skipUnless(os.name == "posix", "requires a POSIX group signal")
    def test_group_kill_failure_falls_back_to_direct_child_and_reports_uncertainty(self):
        original = subprocess.Popen
        processes = []
        def track(*args, **kwargs):
            p = original(*args, **kwargs)
            processes.append(p)
            return p
        try:
            with patch.object(subprocess, "Popen", side_effect=track), patch.object(
                    os, "killpg", side_effect=PermissionError(errno.EACCES, "synthetic group denial")):
                observation = self.run_child("import time;time.sleep(20)", timeout=1)
            self.assert_unavailable(observation, "timeout after 1 seconds")
            self.assertIn("cleanup unconfirmed", observation.error or "")
            self.assertEqual(len(processes), 1)
            self.assertIsNotNone(processes[0].returncode)
        finally:
            # Always reap this exact authored direct child, including legacy red.
            for p in processes:
                if p.poll() is None:
                    p.kill()
                    p.wait(timeout=2)

    def test_pipe_read_failure_cannot_return_partial_output(self):
        original_popen = subprocess.Popen
        original_read = os.read
        processes = []
        hits = []
        def track(*args, **kwargs):
            p = original_popen(*args, **kwargs)
            processes.append(p)
            return p
        def fail(fd, length):
            if processes and processes[0].stdout is not None and not processes[0].stdout.closed and fd == processes[0].stdout.fileno():
                hits.append(fd)
                raise OSError(errno.EIO, "synthetic read failure")
            return original_read(fd, length)
        with patch.object(subprocess, "Popen", side_effect=track), patch.object(os, "read", side_effect=fail):
            observation = self.run_child("import sys;sys.stdout.buffer.write(b'partial')")
        self.assertEqual(len(hits), 1, "actual capture read fault must fire")
        self.assert_unavailable(observation, "pipe")
        self.assertIsNotNone(processes[0].returncode)
        self.assertTrue(all(s is not None and s.closed for s in
                            (processes[0].stdin, processes[0].stdout, processes[0].stderr)))

    def _fault_selector(self, *, unregister=False, close=False):
        normal = selectors.DefaultSelector
        closed = []
        class FaultSelector:
            def __init__(self):
                self.real = normal()

            def __getattr__(self, name):
                return getattr(self.real, name)

            def unregister(self, fd):
                if unregister:
                    raise OSError(errno.EIO, "synthetic selector unregister failure")
                return self.real.unregister(fd)

            def close(self):
                closed.append(True)
                self.real.close()
                if close:
                    raise OSError(errno.EIO, "synthetic selector close failure")
        return patch.object(selectors, "DefaultSelector", FaultSelector), closed

    @unittest.skipUnless(os.name == "posix", "requires selector and owned POSIX process group")
    def test_selector_close_after_reap_never_signals_reaped_group(self):
        fault, closed = self._fault_selector(close=True)
        # Never actually signal any group in this test: the child has already
        # completed and been reaped before the injected cleanup fault.
        with fault, patch.object(os, "killpg", side_effect=AssertionError("must not signal reaped group")) as kill:
            observation = self.run_child("pass")
        self.assertEqual(closed, [True])
        kill.assert_not_called()
        self.assert_unavailable(observation, "cleanup unconfirmed")

    @unittest.skipUnless(os.name == "posix", "requires POSIX selector backend")
    def test_selector_close_failure_preserves_primary_overflow_reason(self):
        fault, closed = self._fault_selector(close=True)
        code = "import sys,time;sys.stdout.buffer.write(b'x'*%d);sys.stdout.flush();time.sleep(20)" % (LIMIT + 1)
        with fault:
            observation = self.run_child(code)
        self.assertEqual(closed, [True])
        self.assert_unavailable(observation, "captured output exceeds limit")
        self.assertIn("cleanup unconfirmed", observation.error or "")

    @unittest.skipUnless(os.name == "posix", "requires POSIX selector backend")
    def test_selector_unregister_failure_still_attempts_close_and_preserves_timeout(self):
        fault, closed = self._fault_selector(unregister=True)
        with fault:
            observation = self.run_child("import time;time.sleep(20)", timeout=1)
        self.assertEqual(closed, [True], "selector close not attempted after unregister failure")
        self.assert_unavailable(observation, "timeout after 1 seconds")
        self.assertIn("cleanup unconfirmed", observation.error or "")

    def test_overflow_reaps_direct_child_and_closes_all_pipe_ends(self):
        original = subprocess.Popen
        processes = []
        def track(*args, **kwargs):
            p = original(*args, **kwargs)
            processes.append(p)
            return p
        code = "import sys;sys.stdout.buffer.write(b'x'*%d)" % (LIMIT + 1)
        with patch.object(subprocess, "Popen", side_effect=track):
            self.assertEqual(self.run_child(code), OVERFLOW)
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].returncode)
        self.assertTrue(all(s is not None and s.closed for s in
                            (processes[0].stdin, processes[0].stdout, processes[0].stderr)))


if __name__ == "__main__":
    unittest.main()
