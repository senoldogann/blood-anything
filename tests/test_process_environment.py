"""Actual Linux native-process preload negative control, plus environment policy."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")


class ProcessEnvironmentTests(unittest.TestCase):
    def test_explicit_compiler_environment_is_not_runtime_environment(self):
        from blood_anything.process_environment import blood_compiler_environment, runtime_environment

        inherited = {"SECRET_TOKEN": "private", "LD_PRELOAD": "/untrusted/preload.so",
                     "DYLD_INSERT_LIBRARIES": "/untrusted/preload.dylib", "NODE_OPTIONS": "--require untrusted",
                     "RUSTC_WRAPPER": "/untrusted/wrapper", "BLOOD_STD_STORE": "/reviewed/std-store",
                     "BLOOD_CC": "/reviewed/clang", "BLOOD_CACHE_DIR": "/reviewed/cache",
                     "LD_LIBRARY_PATH": "/reviewed/toolchain/lib", "PATH": "/reviewed/bin:/usr/bin",
                     "LC_ALL": "fi_FI.UTF-8"}
        with patch.dict(os.environ, inherited):
            target = runtime_environment()
            compiler = blood_compiler_environment()
        self.assertEqual(target["PATH"], "")
        self.assertEqual(target["LC_ALL"], "C")
        self.assertEqual(compiler["LC_ALL"], "C")
        self.assertEqual(compiler["BLOOD_OFFLINE"], "1")
        for key in ("SECRET_TOKEN", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "NODE_OPTIONS", "RUSTC_WRAPPER"):
            self.assertNotIn(key, target)
            self.assertNotIn(key, compiler)
        for key in ("BLOOD_STD_STORE", "BLOOD_CC", "BLOOD_CACHE_DIR", "LD_LIBRARY_PATH"):
            self.assertNotIn(key, target)
            self.assertEqual(compiler[key], inherited[key])

    @unittest.skipUnless(COMPILER and sys.platform.startswith("linux"), "Linux native Blood compiler unavailable")
    def test_native_runtime_and_compiler_do_not_inherit_preload(self):
        cc = shutil.which("cc")
        self.assertIsNotNone(cc, "Linux native lane requires a trusted C compiler for the benign preload control")
        assert cc is not None
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / "preload-marker"
            source_c = root / "marker.c"
            library = root / "marker.so"
            # This controlled library has exactly one effect: write a private
            # test marker if the loader runs its constructor. Never preload it
            # into the harness process itself or any unrelated command.
            source_c.write_text('''#include <fcntl.h>\n#include <unistd.h>\n'''
                                + '__attribute__((constructor)) static void mark(void) {\n'
                                + f' int fd = open({json.dumps(str(marker))}, O_WRONLY | O_CREAT | O_APPEND, 0600);\n'
                                + ' if (fd >= 0) { write(fd, "loaded\\n", 7); close(fd); }\n}\n')
            result = subprocess.run([cc, "-shared", "-fPIC", str(source_c), "-o", str(library)],
                                    cwd=root, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                                    capture_output=True, timeout=15, check=False)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            # Positive control: an explicitly authorized harmless process loads
            # the fixture and produces the marker. Without this, absence proves nothing.
            control = subprocess.run(["/usr/bin/true"], cwd=root, env={"PATH": "", "LC_ALL": "C", "LD_PRELOAD": str(library)},
                                     capture_output=True, timeout=5, check=False)
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertEqual(marker.read_bytes(), b"loaded\n")
            marker.unlink()
            source = root / "fixture.py"
            source.write_text("print(6 * 7)\n")
            output = root / "closed"
            # Changing os.environ inside the already-running test harness does
            # not load the library into Python itself. Only a child that
            # incorrectly inherits this variable can run the marker.
            with patch.dict(os.environ, {"LD_PRELOAD": str(library), "SECRET_TOKEN": "fixture-not-a-credential"}):
                self.assertEqual(cli.migrate(source, output, COMPILER), 0)
            self.assertEqual(json.loads((output / "receipt.json").read_bytes())["status"], "verified")
            self.assertFalse(marker.exists(), "a migration subprocess inherited LD_PRELOAD")
            argv_source = root / "argv.py"
            argv_source.write_text('''import sys
if len(sys.argv) != 2:
    print("usage", file=sys.stderr)
    sys.exit(2)
if not sys.argv[1].isdigit() or len(sys.argv[1]) > 4:
    print("invalid", file=sys.stderr)
    sys.exit(3)
n = int(sys.argv[1])
print(n * 2)
''')
            cases = root / "cases.json"
            cases.write_text(json.dumps({"schema_version": 1, "cases": [
                {"id": "value", "argv": ["21"], "expected": {"stdout": "42\n", "stderr": "", "exit_code": 0}},
                {"id": "usage", "argv": [], "expected": {"stdout": "", "stderr": "usage\n", "exit_code": 2}},
            ]}))
            with patch.dict(os.environ, {"LD_PRELOAD": str(library)}):
                self.assertEqual(cli.migrate(argv_source, root / "argv-native", COMPILER,
                                             profile="python/argv-small-int/v1", cases_path=cases), 0)
            self.assertFalse(marker.exists(), "multi-case source/compiler/target inherited LD_PRELOAD")


if __name__ == "__main__":
    unittest.main()
