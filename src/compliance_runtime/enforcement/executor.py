"""Executors: the thing that actually performs a tool call (ADR-021).

The gateway invokes an ``Executor`` only after the runtime authorizes, so a
denied action never reaches it. In production the executor holds the real
credential and makes the real call. For demos and tests, :class:`SandboxedExecutor`
stands in for the real last step: it appends each executed call to an in-memory
ledger instead of moving anything real, so a test can assert that a blocked
action produced no effect (the ledger stays empty) while an allowed one did.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Executor(ABC):
    """Performs the real tool call. Reached only on an authorized decision."""

    @abstractmethod
    def execute(self, action: str, parameters: dict[str, Any]) -> dict[str, Any]:
        """Perform the call and return a result. Raise to signal failure."""
        raise NotImplementedError


class SandboxedExecutor(Executor):
    """A record-only sandbox standing in for the real last step.

    Records each executed call in :attr:`ledger` rather than performing a real
    side effect. The ledger is the evidence that the block holds: an action the
    gateway denied never appears in it.
    """

    def __init__(self) -> None:
        self.ledger: list[dict[str, Any]] = []

    def execute(self, action: str, parameters: dict[str, Any]) -> dict[str, Any]:
        entry = {"action": action, "parameters": dict(parameters)}
        self.ledger.append(entry)
        return {"status": "executed", **entry}

    @property
    def executed_count(self) -> int:
        """How many calls actually ran through the sandbox."""
        return len(self.ledger)
