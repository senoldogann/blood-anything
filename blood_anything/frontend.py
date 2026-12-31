"""Shared failure boundary and leaf protocol helpers for trusted frontends."""

from collections.abc import Callable
import re

from .python_source import (
    I32_MAX,
    I32_MIN,
    IntProgram,
    UnsupportedSource,
    parse_normalized_expression,
)

_NORMALIZED = re.compile(r"[0-9() +*\-]+", re.ASCII)


class FrontendUnavailable(RuntimeError):
    """The trusted frontend could not establish source admission."""


def unique_object_hook(
    message: str,
) -> Callable[[list[tuple[str, object]]], dict[str, object]]:
    """Return a JSON object hook rejecting duplicate protocol fields."""

    def hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        data = {}
        for key, value in pairs:
            if key in data:
                raise FrontendUnavailable(message)
            data[key] = value
        return data

    return hook


def printable_reason(data: dict, message: str) -> str:
    """Return the reply's bounded printable-ASCII diagnostic reason."""
    reason = data.get("reason")
    if type(reason) is not str or not 1 <= len(reason) <= 200 or any(
        not 32 <= ord(ch) <= 126 for ch in reason
    ):
        raise FrontendUnavailable(message)
    return reason


def checked_normalized_program(value: object, expression: object, label: str) -> IntProgram:
    """Independently recheck a frontend's normalized integer expression."""
    if type(value) is not int or not I32_MIN <= value <= I32_MAX:
        raise FrontendUnavailable(f"{label} returned an invalid integer value")
    if not isinstance(expression, str) or not _NORMALIZED.fullmatch(expression) or not expression.strip():
        raise FrontendUnavailable(f"{label} returned an invalid normalized expression")
    try:
        checked = parse_normalized_expression(expression)
    except UnsupportedSource as error:
        raise FrontendUnavailable(f"{label} returned invalid integer IR") from error
    if checked.value != value:
        raise FrontendUnavailable(f"{label} disagrees with independently checked integer IR")
    return checked
