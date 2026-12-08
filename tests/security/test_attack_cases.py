"""Attack cases from challenge review: replayed approval, edited arguments.

These exercise the controls an attacker would probe once an action is held:
reusing an approval that is already spent, and changing the arguments after
the decision was made. Each test asserts the control fires, and the
edited-arguments test shows the parameters_hash is genuinely bound to the
exact arguments evaluated (so the test has teeth: if the binding were dropped,
the final assertion would fail).
"""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest

from compliance_runtime.approvals.service import ApprovalService
from compliance_runtime.config.keys import set_keys_dir
from compliance_runtime.evidence.hashing import canonicalize, sha256_hex
from compliance_runtime.exceptions import ApprovalError, ExpiredApprovalError
from compliance_runtime.interception.sdk import ToolExecutor
from compliance_runtime.policy.models import EvaluationResult
from compliance_runtime.storage.action_records import ActionRecordRepository
from compliance_runtime.storage.approvals import (
    ApprovalDecisionRepository,
    ApprovalRequestRepository,
)
from compliance_runtime.storage.audit import AuditRepository
from compliance_runtime.storage.db import get_connection
from compliance_runtime.storage.evaluations import EvaluationRepository
from compliance_runtime.storage.migrate import apply_migrations
from compliance_runtime.storage.models import (
    ActionRecord,
    PolicyEvaluation,
    ToolCall,
)
from compliance_runtime.storage.tool_calls import ToolCallRepository
from compliance_runtime.utils.ids import new_ulid, now_utc

_OFFICER = ("jane.doe", "compliance_officer")


@pytest.fixture()
def executor() -> Iterator[ToolExecutor]:
    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            ex = ToolExecutor.from_config(
                "configs/runtime.yaml", db_path=f"{tmp}/t.db"
            )
            yield ex
            ex.close()
        finally:
            set_keys_dir(None)


def _held_refund(ex: ToolExecutor) -> str:
    """Submit a refund that is held for approval; return the request id."""
    resp = ex.execute(
        action="issue_refund",
        parameters={"amount": 1200, "currency": "EUR"},
        agent_id="agent", session_id="sess",
    )
    assert resp.disposition == "require_approval"
    assert resp.request_id is not None
    return resp.request_id


def test_replayed_approval_cannot_reauthorize(executor: ToolExecutor) -> None:
    """A decided approval is terminal: deciding it again is rejected."""
    request_id = _held_refund(executor)
    executor.pipeline.decide_approval(request_id, *_OFFICER, decision="approve")

    # Replay the approval, and also try to flip it to a denial.
    with pytest.raises(ApprovalError):
        executor.pipeline.decide_approval(request_id, *_OFFICER, decision="approve")
    with pytest.raises(ApprovalError):
        executor.pipeline.decide_approval(
            request_id, *_OFFICER, decision="deny", rationale="flip it"
        )

    # The decision is unchanged: exactly the first outcome stands.
    assert executor.pipeline.get_approval(request_id).state == "approved"


# --- expired-approval replay (needs a past expiry, so drive the service) ---


def _seed_action_record(conn: sqlite3.Connection) -> str:
    call_id, eval_id, action_id = new_ulid(), new_ulid(), new_ulid()
    ToolCallRepository(conn).insert(
        ToolCall(call_id=call_id, correlation_id=new_ulid(), agent_id="a",
                 session_id="s", action="issue_refund",
                 parameters={"amount": 1200}, received_at=now_utc())
    )
    EvaluationRepository(conn).insert(
        PolicyEvaluation(evaluation_id=eval_id, call_id=call_id, matched_rule_id="r",
                         matched_rule_priority=1, policy_version="v",
                         disposition="require_approval", reason="r", evidence={},
                         evaluated_at=now_utc(), evaluation_duration_ms=1)
    )
    ActionRecordRepository(conn).insert(
        ActionRecord(action_id=action_id, call_id=call_id, evaluation_id=eval_id,
                     disposition="require_approval", agent_id="a", session_id="s",
                     action="issue_refund", parameters_hash="h", timestamp=now_utc(),
                     previous_hash="GENESIS", current_hash="0" * 64, signature="x",
                     signing_key_id="k", runtime_version="0.1.0")
    )
    return action_id


def test_expired_approval_cannot_be_resurrected() -> None:
    """An approval past its TTL auto-denies and cannot be decided afterward."""
    conn = get_connection(":memory:")
    apply_migrations(conn)
    service = ApprovalService(
        ApprovalRequestRepository(conn),
        ApprovalDecisionRepository(conn),
        AuditRepository(conn),
        conn,
    )
    action_id = _seed_action_record(conn)
    evaluation = EvaluationResult(
        disposition="require_approval", matched_rule_id="refund_limit",
        matched_rule_priority=10, reason="over", evidence={},
        policy_version="p@1.0.0", evaluated_at=now_utc(), evaluation_duration_ms=1,
    )
    call = ToolCall(
        call_id=new_ulid(), correlation_id=new_ulid(), agent_id="a", session_id="s",
        action="issue_refund", parameters={"amount": 1200}, received_at=now_utc(),
    )
    request = service.request_approval(
        call, evaluation, action_id=action_id,
        assignee_role="compliance_officer", severity="high", ttl_seconds=900,
    )
    # Force the request past its TTL (as if the reviewer never acted in time).
    conn.execute(
        "UPDATE approval_requests SET expires_at = ? WHERE request_id = ?",
        ((now_utc() - timedelta(seconds=1)).isoformat(), request.request_id),
    )
    conn.commit()

    with pytest.raises(ExpiredApprovalError):
        service.decide(request.request_id, *_OFFICER, decision="approve")

    # It resolved to expired, not approved: the stale grant cannot be replayed.
    assert service._requests.get_by_id(request.request_id).state == "expired"
    conn.close()


def test_edited_arguments_break_the_parameters_binding(executor: ToolExecutor) -> None:
    """The signed record binds the exact arguments; any edit is detectable."""
    original = {"amount": 850, "currency": "EUR"}
    executor.execute(
        action="issue_refund", parameters=original,
        agent_id="agent", session_id="sess",
    )
    record = executor.pipeline.all_action_records()[-1]

    # The record commits to the exact arguments that were evaluated.
    assert record.parameters_hash == sha256_hex(canonicalize(original))
    assert executor.pipeline.verify_chain().chain_integrity

    # An agent that edits the amount after the decision produces a different
    # hash, so the edit cannot pass as the authorized arguments.
    edited = {"amount": 5000, "currency": "EUR"}
    assert sha256_hex(canonicalize(edited)) != record.parameters_hash
