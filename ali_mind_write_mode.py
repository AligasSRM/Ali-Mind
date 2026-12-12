"""Fail-closed user-controlled write-mode gate for Ali-Mind.

This module only decides whether a proposed change may be forwarded to the
trusted host for its separate approval. It never writes files or calls GitHub.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from threading import RLock
from typing import Iterable


class WriteMode(str, Enum):
    READ_ONLY = "READ_ONLY"
    WRITE_ENABLED = "WRITE_ENABLED"


class WriteDecision(str, Enum):
    DENY = "DENY"
    REQUIRE_ANDROID_APPROVAL = "REQUIRE_ANDROID_APPROVAL"


class WriteOperation(str, Enum):
    CREATE = "create"
    UPDATE = "update"
    DOCUMENT = "document"


@dataclass(frozen=True)
class WriteModeSnapshot:
    mode: WriteMode
    generation: int


@dataclass(frozen=True)
class WriteModeEvent:
    sequence: int
    actor: str
    mode: WriteMode
    generation: int


@dataclass(frozen=True)
class WriteRequest:
    repository: str
    branch: str
    operation: str
    paths: tuple[str, ...]
    expected_head_sha: str


@dataclass(frozen=True)
class WriteEvaluation:
    decision: WriteDecision
    reason: str
    mode_generation: int

    @property
    def may_request_android_approval(self) -> bool:
        return self.decision == WriteDecision.REQUIRE_ANDROID_APPROVAL


_SHA1_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_ALLOWED_OPERATIONS = frozenset(item.value for item in WriteOperation)
_MAX_PATHS = 100
_MAX_PATH_LENGTH = 512


def _safe_repository_path(path: str) -> bool:
    if not isinstance(path, str) or not path or len(path) > _MAX_PATH_LENGTH:
        return False
    if path.startswith("/") or "\\" in path or "\x00" in path:
        return False
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return False
    if any(part.casefold() == ".git" for part in parts):
        return False
    if len(parts) >= 2 and parts[0] == ".github" and parts[1] == "workflows":
        return False
    return True


class WriteModeController:
    """Thread-safe, process-local write-mode switch.

    A fresh controller always starts in READ_ONLY. Enabling requires an
    explicit confirmation and a non-empty actor label. Disabling increments
    the generation so downstream adapters can reject stale requests.
    """

    def __init__(self) -> None:
        self._lock = RLock()
        self._mode = WriteMode.READ_ONLY
        self._generation = 0
        self._events: list[WriteModeEvent] = []

    def snapshot(self) -> WriteModeSnapshot:
        with self._lock:
            return WriteModeSnapshot(self._mode, self._generation)

    def audit_events(self) -> tuple[WriteModeEvent, ...]:
        """Return this process's mode-change history; it is not durable."""
        with self._lock:
            return tuple(self._events)

    def enable_write_mode(self, actor: str, *, confirmed: bool) -> WriteModeSnapshot:
        actor = actor.strip() if isinstance(actor, str) else ""
        if not actor:
            raise ValueError("A non-empty actor label is required.")
        if confirmed is not True:
            raise PermissionError("Explicit user confirmation is required.")
        with self._lock:
            if self._mode != WriteMode.WRITE_ENABLED:
                self._generation += 1
                self._mode = WriteMode.WRITE_ENABLED
                self._record_event(actor)
            return WriteModeSnapshot(self._mode, self._generation)

    def disable_write_mode(self, actor: str, *, confirmed: bool) -> WriteModeSnapshot:
        actor = actor.strip() if isinstance(actor, str) else ""
        if not actor:
            raise ValueError("A non-empty actor label is required.")
        if confirmed is not True:
            raise PermissionError("Explicit user confirmation is required.")
        with self._lock:
            if self._mode != WriteMode.READ_ONLY:
                self._generation += 1
                self._mode = WriteMode.READ_ONLY
                self._record_event(actor)
            return WriteModeSnapshot(self._mode, self._generation)

    def evaluate_write_request(self, request: WriteRequest) -> WriteEvaluation:
        """Gate a proposal; success means Android approval may be requested.

        This method does not authorize or execute a filesystem/Git operation.
        """
        with self._lock:
            generation = self._generation
            if self._mode != WriteMode.WRITE_ENABLED:
                return WriteEvaluation(
                    WriteDecision.DENY,
                    "Write mode is disabled; the request remains read-only.",
                    generation,
                )

            if not isinstance(request, WriteRequest):
                return WriteEvaluation(WriteDecision.DENY, "Invalid write request.", generation)
            if not request.repository.strip() or not request.branch.strip():
                return WriteEvaluation(WriteDecision.DENY, "Repository and branch are required.", generation)
            if request.branch == "main":
                return WriteEvaluation(WriteDecision.DENY, "Direct writes to main are prohibited.", generation)
            if request.operation not in _ALLOWED_OPERATIONS:
                return WriteEvaluation(
                    WriteDecision.DENY,
                    "Operation is outside the permitted create/update/document scope.",
                    generation,
                )
            if not _SHA1_RE.fullmatch(request.expected_head_sha or ""):
                return WriteEvaluation(
                    WriteDecision.DENY,
                    "A valid expected branch-head SHA is required.",
                    generation,
                )
            if not request.paths or len(request.paths) > _MAX_PATHS:
                return WriteEvaluation(WriteDecision.DENY, "A bounded, non-empty path list is required.", generation)
            if len(set(request.paths)) != len(request.paths):
                return WriteEvaluation(WriteDecision.DENY, "Duplicate target paths are not allowed.", generation)
            if not all(_safe_repository_path(path) for path in request.paths):
                return WriteEvaluation(WriteDecision.DENY, "Unsafe or prohibited repository path.", generation)

            return WriteEvaluation(
                WriteDecision.REQUIRE_ANDROID_APPROVAL,
                "The proposal may be forwarded for separate Android approval; no write was performed.",
                generation,
            )

    def _record_event(self, actor: str) -> None:
        self._events.append(
            WriteModeEvent(
                sequence=len(self._events) + 1,
                actor=actor,
                mode=self._mode,
                generation=self._generation,
            )
        )
