"""Bounded, independent argv case manifests. Never provide goldens to the emitter."""

from collections.abc import Callable
from dataclasses import dataclass
import json
from pathlib import Path
import os
import re
import stat

from .evidence import Observation
from .python_source import UnsupportedSource

MAX_MANIFEST_BYTES = 256 * 1024
MAX_CASES = 256
MAX_EXPECTED_BYTES = 256


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    argv: tuple[str, ...]
    expected: Observation


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise UnsupportedSource('case manifest contains a duplicate JSON key')
        obj[key] = value
    return obj


def _exact_object(value: object, fields: set[str], context: str) -> dict:
    if not isinstance(value, dict) or set(value) != fields:
        raise UnsupportedSource(f'{context} must contain exactly the required fields')
    return value


def _stream(value: object, max_expected_bytes: int) -> bytes:
    if not isinstance(value, str):
        raise UnsupportedSource('expected streams must be UTF-8 strings')
    try:
        encoded = value.encode('utf-8')
    except UnicodeError as error:
        raise UnsupportedSource('expected streams must be UTF-8 strings') from error
    if len(encoded) > max_expected_bytes:
        raise UnsupportedSource('expected stream exceeds size limit')
    return encoded


def read_case_manifest(
    path: Path, *, validate_argv: Callable[[tuple[str, ...]], object], max_expected_bytes: int,
) -> tuple[bytes, tuple[Case, ...]]:
    # The selected source gate owns argv semantics; case parsing owns provenance and structure.
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise UnsupportedSource('case manifest must be a regular file')
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UnsupportedSource('case manifest exceeds size limit')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
    except (UnicodeError, ValueError, RecursionError) as error:
        if isinstance(error, UnsupportedSource):
            raise
        raise UnsupportedSource('case manifest must be valid, bounded UTF-8 JSON') from error
    manifest = _exact_object(data, {'schema_version', 'cases'}, 'case manifest')
    schema, records = manifest['schema_version'], manifest['cases']
    if type(schema) is not int or schema != 1:
        raise UnsupportedSource('unsupported case manifest schema version')
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_CASES:
        raise UnsupportedSource('case manifest must contain 1–256 cases')
    ids: set[str] = set()
    arguments: set[tuple[str, ...]] = set()
    cases = []
    for record in records:
        obj = _exact_object(record, {'id', 'argv', 'expected'}, 'case')
        case_id, args = obj['id'], obj['argv']
        if not isinstance(case_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', case_id):
            raise UnsupportedSource('case ID must be a short ASCII identifier')
        if case_id in ids:
            raise UnsupportedSource('case manifest contains duplicate case IDs')
        if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            raise UnsupportedSource('argv must be a list of strings')
        argv = tuple(args)
        validate_argv(argv)
        if argv in arguments:
            raise UnsupportedSource('case manifest contains duplicate argv inputs')
        expected = _exact_object(obj['expected'], {'stdout', 'stderr', 'exit_code'}, 'expected observation')
        exit_code = expected['exit_code']
        if type(exit_code) is not int or not 0 <= exit_code <= 125:
            raise UnsupportedSource('expected exit code must be an integer from 0 to 125')
        cases.append(Case(case_id, argv, Observation(_stream(expected['stdout'], max_expected_bytes),
                                                      _stream(expected['stderr'], max_expected_bytes), exit_code)))
        ids.add(case_id)
        arguments.add(argv)
    return raw, tuple(cases)
