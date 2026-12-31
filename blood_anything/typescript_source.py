"""Validate TypeScript frontend protocol and isolate its local Node environment."""

import json
import os
import re

from .evidence import Observation
from .python_source import IntProgram, I32_MAX, I32_MIN, UnsupportedSource, parse_normalized_expression

PARSER_PIN = "6.0.3"
_NORMALIZED = re.compile(r"[0-9() +*\-]+", re.ASCII)


class FrontendUnavailable(RuntimeError):
    """The trusted frontend could not establish source admission."""


def node_environment() -> dict[str, str]:
    """No inherited NODE_OPTIONS, NODE_PATH, preload/coverage or credentials."""
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt" and "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data = {}
    for key, value in pairs:
        if key in data:
            raise FrontendUnavailable("TypeScript parser returned duplicate protocol fields")
        data[key] = value
    return data


def _reason(data: dict) -> str:
    reason = data.get("reason")
    if not isinstance(reason, str) or not 1 <= len(reason) <= 200 or any(not 32 <= ord(ch) <= 126 for ch in reason):
        raise FrontendUnavailable("TypeScript parser returned an invalid diagnostic")
    return reason


def decode_parser_response(observation: Observation) -> IntProgram:
    """Fail closed on unavailable tools; independently check neutral integer IR."""
    if observation.error or observation.exit_code != 0 or observation.stderr:
        raise FrontendUnavailable("TypeScript parser could not run cleanly; check the pinned local installation")
    try:
        data = json.loads(observation.stdout.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise FrontendUnavailable("TypeScript parser returned invalid JSON") from error
    if not isinstance(data, dict):
        raise FrontendUnavailable("TypeScript parser returned an invalid protocol object")
    status = data.get("status")
    if status == "not_run" and set(data) == {"status", "reason"}:
        raise FrontendUnavailable(_reason(data))
    if data.get("parser_version") != PARSER_PIN:
        raise FrontendUnavailable(f"expected trusted TypeScript parser {PARSER_PIN}")
    if status == "unsupported" and set(data) == {"status", "reason", "parser_version"}:
        raise UnsupportedSource(_reason(data))
    if status != "admitted" or set(data) != {"status", "value", "expression", "parser_version"}:
        raise FrontendUnavailable("TypeScript parser returned an invalid protocol object")
    value, expression = data["value"], data["expression"]
    if type(value) is not int or not I32_MIN <= value <= I32_MAX:
        raise FrontendUnavailable("TypeScript parser returned an invalid integer value")
    if not isinstance(expression, str) or not _NORMALIZED.fullmatch(expression) or not expression.strip():
        raise FrontendUnavailable("TypeScript parser returned an invalid normalized expression")
    try:
        checked = parse_normalized_expression(expression)
    except UnsupportedSource as error:
        raise FrontendUnavailable("TypeScript parser returned invalid integer IR") from error
    if checked.value != value:
        raise FrontendUnavailable("TypeScript parser disagrees with independently checked integer IR")
    return checked
