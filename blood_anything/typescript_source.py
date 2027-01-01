"""Validate TypeScript frontend protocol and isolate its local Node environment."""

import json

from .evidence import Observation
from .frontend import (
    FrontendUnavailable,
    checked_normalized_program,
    printable_reason,
    unique_object_hook,
)
from .process_environment import runtime_environment
from .python_source import IntProgram, UnsupportedSource

PARSER_PIN = "6.0.3"


def node_environment() -> dict[str, str]:
    """No inherited NODE_OPTIONS, NODE_PATH, preload/coverage or credentials."""
    return runtime_environment()


def decode_parser_response(observation: Observation) -> IntProgram:
    """Fail closed on unavailable tools; independently check neutral integer IR."""
    if observation.error or observation.exit_code != 0 or observation.stderr:
        raise FrontendUnavailable("TypeScript parser could not run cleanly; check the pinned local installation")
    try:
        data = json.loads(observation.stdout.decode("utf-8"), object_pairs_hook=unique_object_hook("TypeScript parser returned duplicate protocol fields"))
    except (UnicodeError, ValueError, RecursionError) as error:
        raise FrontendUnavailable("TypeScript parser returned invalid JSON") from error
    if not isinstance(data, dict):
        raise FrontendUnavailable("TypeScript parser returned an invalid protocol object")
    status = data.get("status")
    if status == "not_run" and set(data) == {"status", "reason"}:
        raise FrontendUnavailable(printable_reason(data, "TypeScript parser returned an invalid diagnostic"))
    if data.get("parser_version") != PARSER_PIN:
        raise FrontendUnavailable(f"expected trusted TypeScript parser {PARSER_PIN}")
    if status == "unsupported" and set(data) == {"status", "reason", "parser_version"}:
        raise UnsupportedSource(printable_reason(data, "TypeScript parser returned an invalid diagnostic"))
    if status != "admitted" or set(data) != {"status", "value", "expression", "parser_version"}:
        raise FrontendUnavailable("TypeScript parser returned an invalid protocol object")
    return checked_normalized_program(data["value"], data["expression"], "TypeScript parser")
