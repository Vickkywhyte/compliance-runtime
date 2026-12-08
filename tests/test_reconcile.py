"""Reconciling a decision with the receiver's record (ADR-023)."""

from __future__ import annotations

from compliance_runtime.enforcement.reconcile import ReceiverRecord, reconcile


def test_deny_with_no_effect_is_coherent() -> None:
    r = reconcile("c1", "deny", ReceiverRecord("c1", effected=False))
    assert r.status == "coherent"


def test_allow_with_effect_is_coherent() -> None:
    r = reconcile("c1", "allow", ReceiverRecord("c1", effected=True))
    assert r.status == "coherent"


def test_deny_but_effected_is_a_violation() -> None:
    # The gate said no, the money moved anyway: the signal worth catching.
    r = reconcile("c1", "deny", ReceiverRecord("c1", effected=True))
    assert r.status == "violation"


def test_allow_but_not_effected_is_a_violation() -> None:
    r = reconcile("c1", "allow", ReceiverRecord("c1", effected=False))
    assert r.status == "violation"


def test_held_but_effected_is_a_violation() -> None:
    # A held action should not have executed before release.
    r = reconcile("c1", "require_approval", ReceiverRecord("c1", effected=True))
    assert r.status == "violation"


def test_missing_receiver_record_is_unproven() -> None:
    # Silence is never read as success.
    r = reconcile("c1", "allow", None)
    assert r.status == "unproven"
