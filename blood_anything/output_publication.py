"""Stage complete artifacts before no-clobber publication in the owned output.

Synchronous publication failures roll back owned names where possible. Two
separate names are not a crash-atomic transaction: use successful exit status,
a verified receipt and its binary digest together. This is not protection against a hostile same-user
process modifying the private output directory between filesystem operations.
"""

from dataclasses import dataclass
import errno
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import sys
from typing import BinaryIO, Callable
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class _Staged:
    path: Path
    identity: os.stat_result


def _remove_owned(path: Path, identity: os.stat_result) -> bool:
    """Return whether the known inode is gone; preserve unknown/replaced names."""
    try:
        if os.path.samestat(path.lstat(), identity):
            path.unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError as error:
        print(f"Cannot clean owned publication file {path.name}: {error.strerror}", file=sys.stderr)
        return False


def _require_owned_path(stage: _Staged) -> None:
    if not os.path.samestat(stage.path.lstat(), stage.identity):
        raise OSError(errno.EIO, "owned publication stage changed")


def _require_owned_stream(stage: _Staged, stream: BinaryIO) -> None:
    if not os.path.samestat(os.fstat(stream.fileno()), stage.identity):
        raise OSError(errno.EIO, "opened publication stage changed")


def _rollback_link_error(stage: _Staged, final: Path, attempted: bool, error: BaseException) -> bool:
    # EEXIST is the no-clobber collision outcome, not ownership of a final
    # name. Preserve it. Other link errors can have an uncertain effect (e.g.
    # an adapter loses acknowledgment), so remove only the known staged inode.
    if not attempted:
        return True
    if isinstance(error, FileExistsError):
        # Never unlink a colliding name, even an alias of our stage. If the
        # existing receipt is our same inode or cannot be inspected, retain
        # matching binary evidence and keep the operation's failure status.
        try:
            return not os.path.samestat(final.lstat(), stage.identity)
        except FileNotFoundError:
            return True
        except OSError as inspection_error:
            print(f"Cannot inspect colliding publication file {final.name}: {inspection_error.strerror}",
                  file=sys.stderr)
            return False
    return _remove_owned(final, stage.identity)


class OutputPublication:
    """Track only staging paths created by this invocation."""

    def __init__(self, directory: Path, binary_name: str):
        self.directory = directory
        self.binary_name = binary_name
        self.binary: _Staged | None = None
        self._stages: list[_Staged] = []

    def __enter__(self) -> "OutputPublication":
        return self

    def __exit__(self, *exc: object) -> None:
        for stage in tuple(self._stages):
            self._discard(stage)

    def _discard(self, stage: _Staged) -> None:
        if _remove_owned(stage.path, stage.identity) and stage in self._stages:
            self._stages.remove(stage)

    def _stage(self, name: str, write: Callable[[BinaryIO], object]) -> _Staged:
        path = self.directory / f".{name}.{uuid4().hex}.tmp"
        stage = None
        try:
            # Exclusive create, and record the actual new inode before writing.
            # A failed open/collision gives us no ownership of that name.
            with path.open("xb") as stream:
                stage = _Staged(path, os.fstat(stream.fileno()))
                self._stages.append(stage)
                if not os.path.samestat(path.lstat(), stage.identity):
                    raise OSError(errno.EIO, "opened publication stage name was replaced")
                write(stream)
            # The context exit includes any buffered-write/close failure.
            assert stage is not None
            return stage
        except BaseException:
            if stage is not None:
                self._discard(stage)
            raise

    def prepare_binary(self, source: Path, tested_hash: str) -> bool:
        stage = None
        try:
            with source.open("rb") as binary:
                stage = self._stage(self.binary_name, lambda output: shutil.copyfileobj(binary, output))
            with stage.path.open("rb") as copied:
                _require_owned_stream(stage, copied)
                copied_hash = file_digest(copied, "sha256").hexdigest()
                if copied_hash == tested_hash:
                    _require_owned_path(stage)
                    # Change mode on our opened inode, not a possibly replaced
                    # path. On hosts without fchmod use the verified path;
                    # as elsewhere a hostile same-user TOCTOU is out of scope.
                    if hasattr(os, "fchmod"):
                        os.fchmod(copied.fileno(), 0o700)
                    else:
                        stage.path.chmod(0o700)
            if copied_hash != tested_hash:
                self._discard(stage)
                return False
            self.binary = stage
            return True
        except BaseException:
            if stage is not None:
                self._discard(stage)
            raise

    def _stage_receipt(self, receipt: dict) -> _Staged:
        data = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode("utf-8")
        def write(stream: BinaryIO) -> None:
            if stream.write(data) != len(data):
                raise OSError(errno.EIO, "short migration receipt write")
        stage = self._stage("receipt.json", write)
        with stage.path.open("rb") as stream:
            _require_owned_stream(stage, stream)
            if stream.read(len(data) + 1) != data:
                raise OSError(errno.EIO, "staged migration receipt differs from expected bytes")
        return stage

    def publish_receipt(self, receipt: dict) -> None:
        if receipt["status"] != "verified":
            receipt.pop("binary_sha256", None)
            if self.binary is not None:
                self._discard(self.binary)
                self.binary = None
        elif self.binary is None:
            raise OSError(errno.EIO, "verified migration has no prepared binary")

        # Both complete, checked files exist as private stages before the
        # binary can become visible. Receipt staging failure publishes neither.
        staged_receipt = self._stage_receipt(receipt)
        published_binary = None
        artifact = self.directory / self.binary_name
        if self.binary is not None:
            attempted = False
            try:
                _require_owned_path(self.binary)
                # Same-directory hardlink creation refuses an existing name;
                # never fall back to an overwriting rename on an unsupported FS.
                attempted = True
                os.link(self.binary.path, artifact)
            except BaseException as error:
                _rollback_link_error(self.binary, artifact, attempted, error)
                if not isinstance(error, OSError):
                    raise
                # Preserve a colliding final name; if feasible, record a failed
                # migration rather than a verified receipt with no artifact.
                self._discard(staged_receipt)
                self._discard(self.binary)
                self.binary = None
                receipt.pop("binary_sha256", None)
                receipt.update(status="failed", reason=f"Cannot publish migration binary: {error.strerror}")
                staged_receipt = self._stage_receipt(receipt)
            else:
                published_binary = self.binary
        final_receipt = self.directory / "receipt.json"
        attempted = False
        try:
            _require_owned_path(staged_receipt)
            attempted = True
            os.link(staged_receipt.path, final_receipt)
        except BaseException as error:
            # First remove any known effect of a failed receipt publication.
            # If receipt cleanup itself fails, retain matching binary evidence
            # rather than intentionally leaving a dangling verified receipt.
            receipt_removed = _rollback_link_error(staged_receipt, final_receipt, attempted, error)
            if published_binary is not None and receipt_removed:
                _remove_owned(artifact, published_binary.identity)
            raise
