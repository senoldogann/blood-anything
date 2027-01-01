"""Test-only ordered fresh-process observations; keep per-row exceptions."""
from concurrent.futures import ThreadPoolExecutor
import os
from unittest import SkipTest


def run_concurrently(function, items):
    """Preserve each ordinary failure for the caller's original subTest."""
    def capture(item):
        try:
            return function(item), None
        except SkipTest as error:
            # A worker must produce an observation or fail its row, not skip it.
            failure = AssertionError(f"oracle row requested an unexpected skip: {error}")
            failure.__cause__ = error
            return None, failure
        except Exception as error:
            return None, error

    workers = min(8, os.cpu_count() or 1, len(items))
    if workers <= 1:
        return [capture(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(capture, items))
