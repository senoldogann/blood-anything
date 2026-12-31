"""Assess one black-box process case. No runtime-isolation claims are implied."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Observation:
    """Raw captured channels and normal return code; error is a runner failure."""

    stdout: bytes
    stderr: bytes
    exit_code: int | None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Verdict:
    """A claim about a single attempted input, not general equivalence."""

    status: Literal["verified", "failed", "not_run"]
    reason: str
    mismatches: tuple[str, ...] = ()


def _unavailable(observation: Observation | None) -> str | None:
    if observation is None:
        return "missing observation"
    if observation.error is not None:
        return "runner error"
    if type(observation.exit_code) is not int or observation.exit_code < 0:
        return "missing normal exit"
    if type(observation.stdout) is not bytes or type(observation.stderr) is not bytes:
        return "missing raw output"
    return None


def compare_source(source: Observation | None, expected: Observation) -> Verdict:
    """Check the original independently without pretending that a target ran."""
    for name, observation in (("expected", expected), ("source", source)):
        issue = _unavailable(observation)
        if issue is not None:
            return Verdict("not_run", f"{name}: {issue}")
    assert source is not None
    differences = tuple(f"source.{field}" for field in ("stdout", "stderr", "exit_code")
                        if getattr(source, field) != getattr(expected, field))
    if differences:
        return Verdict("failed", "source differs from expected", differences)
    return Verdict("verified", "source matched expected")


def compare_observations(
    source: Observation | None, target: Observation | None, expected: Observation
) -> Verdict:
    """Require independent expected results, source, and target for this case.

    No trimming, decoding, majority vote, or equality of process failures. An
    intentional nonzero exit is observable; a harness failure or signal isn't.
    The verdict names differing fields but does not publish private output.
    """
    for name, observation in (("expected", expected), ("source", source), ("target", target)):
        issue = _unavailable(observation)
        if issue is not None:
            return Verdict("not_run", f"{name}: {issue}")

    assert source is not None and target is not None
    differences = tuple(
        f"{name}.{field}"
        for name, observed in (("source", source), ("target", target))
        for field in ("stdout", "stderr", "exit_code")
        if getattr(observed, field) != getattr(expected, field)
    )
    if differences:
        return Verdict("failed", "observations differ from expected", differences)
    return Verdict("verified", "both processes matched this expected case")
