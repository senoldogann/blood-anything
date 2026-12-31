"""Explicit runtime and trusted compiler process environments.

These policies remove inherited preloads and unrelated application credentials;
these subprocesses are not an OS-level security sandbox.
"""

import os


# Preserve only documented local toolchain configuration and conventional
# writable/cache paths. Loader search paths here are a trusted compiler setup
# choice, never inherited by source or generated executable observations.
_BLOOD_COMPILER_KEYS = (
    "PATH", "HOME", "USERPROFILE", "SystemRoot", "LOCALAPPDATA", "TMPDIR", "TEMP", "TMP",
    "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
    "BLOOD_STD_STORE", "BLOOD_CC", "BLOOD_CACHE_DIR", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
)


def runtime_environment() -> dict[str, str]:
    """Deterministic minimal environment for the admitted pure CLI profiles."""
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt" and "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def blood_compiler_environment() -> dict[str, str]:
    """Trusted configured compiler/linker environment, separate from runtime."""
    env = {key: os.environ[key] for key in _BLOOD_COMPILER_KEYS if key in os.environ}
    env.setdefault("PATH", os.defpath)
    env["LC_ALL"] = "C"
    env["BLOOD_OFFLINE"] = "1"
    return env
