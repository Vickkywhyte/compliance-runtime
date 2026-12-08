"""Reconcile the runtime's decision with the receiving system's record (ADR-023).

A signed decision proves what the runtime decided. It does not prove what the
receiving system actually did; the runtime never touches that system. To check
the outcome, the receiver must emit its own record, and the two are joined by
``correlation_id`` and classified:

- coherent  the decision and the downstream effect agree
- violation the gate and the world disagree (e.g. denied but the money moved) —
            the most valuable signal the pair can produce
- unproven  the receiver said nothing, so the outcome is not confirmed; silence
            is never read as success

This is deterministic and LLM-free. The receiver record here is a plain
structure; a production receiver would sign it under its own key, so the proof
does not rest on the runtime vouching for both sides.
"""

from __future__ import annotations

from dataclasses import dataclass

# Dispositions under which the receiver is expected to have effected the call.
_EFFECT_EXPECTED = frozenset({"allow", "allow_with_flag"})


@dataclass
class ReceiverRecord:
    """What the receiving system reports for one correlation id."""

    correlation_id: str
    effected: bool
    signer: str = ""  # the receiver's own key id, in a signed deployment


@dataclass
class ReconcileResult:
    """The outcome of joining a decision with the receiver's record."""

    correlation_id: str
    disposition: str
    status: str  # "coherent" | "violation" | "unproven"
    detail: str


def reconcile(
    correlation_id: str,
    disposition: str,
    receiver: ReceiverRecord | None,
) -> ReconcileResult:
    """Join one decision with the receiver's record and classify the outcome."""
    expected = disposition in _EFFECT_EXPECTED

    if receiver is None:
        return ReconcileResult(
            correlation_id, disposition, "unproven",
            "no receiver record; outcome not confirmed",
        )
    if receiver.effected == expected:
        return ReconcileResult(
            correlation_id, disposition, "coherent",
            "decision and downstream effect agree",
        )
    if receiver.effected and not expected:
        return ReconcileResult(
            correlation_id, disposition, "violation",
            "action was effected despite a non-authorizing decision",
        )
    return ReconcileResult(
        correlation_id, disposition, "violation",
        "action was authorized but the receiver shows no effect",
    )
