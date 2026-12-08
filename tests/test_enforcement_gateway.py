"""EnforcementGateway: a deny actually binds, and release re-checks the policy.

These prove the gateway closes the gap the core runtime leaves open: a denied
or un-approved action never reaches the executor, and a held action is released
only after approval and only if the policy has not moved since the grant.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from compliance_runtime.config.keys import set_keys_dir
from compliance_runtime.enforcement.context import DictContextResolver
from compliance_runtime.enforcement.executor import SandboxedExecutor
from compliance_runtime.enforcement.gateway import EnforcementGateway
from compliance_runtime.interception.pipeline import RuntimePipeline
from compliance_runtime.interception.sdk import ToolExecutor

_OFFICER = ("jane.doe", "compliance_officer")


@pytest.fixture()
def gw() -> Iterator[tuple[EnforcementGateway, SandboxedExecutor, ToolExecutor]]:
    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            runtime = ToolExecutor.from_config(
                "configs/runtime.yaml", db_path=f"{tmp}/t.db"
            )
            sandbox = SandboxedExecutor()
            yield EnforcementGateway(runtime, sandbox), sandbox, runtime
            runtime.close()
        finally:
            set_keys_dir(None)


def test_allow_reaches_the_executor(gw) -> None:
    gateway, sandbox, _ = gw
    result = gateway.invoke("issue_refund", {"amount": 100}, "a", "s")
    assert result.outcome == "executed" and result.executed
    assert sandbox.executed_count == 1


def test_deny_never_reaches_the_executor(gw) -> None:
    gateway, sandbox, _ = gw
    result = gateway.invoke(
        "issue_refund", {"amount": 1200}, "a", "s",
        entity_context={"fraud_flags": ["chargeback_risk"]},
    )
    assert result.outcome == "blocked" and not result.executed
    assert sandbox.executed_count == 0  # the block held; no effect downstream


def test_unknown_action_is_blocked_by_default(gw) -> None:
    # Fail-closed default (ADR-020) means an unrecognised tool is stopped here.
    gateway, sandbox, _ = gw
    result = gateway.invoke("wire_transfer_to_unknown", {"amount": 9999}, "a", "s")
    assert result.outcome == "blocked" and sandbox.executed_count == 0


def test_held_action_is_not_executed_until_released(gw) -> None:
    gateway, sandbox, _ = gw
    held = gateway.invoke("issue_refund", {"amount": 1200}, "a", "s")
    assert held.outcome == "held" and not held.executed
    assert sandbox.executed_count == 0
    assert held.request_id is not None


def test_release_executes_after_approval(gw) -> None:
    gateway, sandbox, runtime = gw
    held = gateway.invoke("issue_refund", {"amount": 1200}, "a", "s")
    runtime.pipeline.decide_approval(held.request_id, *_OFFICER, decision="approve")

    released = gateway.release(
        held.request_id, "issue_refund", {"amount": 1200},
        held_action_id=held.action_id,
    )
    assert released.outcome == "executed" and released.executed
    assert sandbox.executed_count == 1


def test_release_refused_without_approval(gw) -> None:
    gateway, sandbox, _ = gw
    held = gateway.invoke("issue_refund", {"amount": 1200}, "a", "s")
    released = gateway.release(
        held.request_id, "issue_refund", {"amount": 1200},
        held_action_id=held.action_id,
    )
    assert released.outcome == "held" and sandbox.executed_count == 0


def test_resolver_supplies_facts_the_agent_omitted(gw) -> None:
    # The agent omits the fraud flag, but the trusted resolver supplies it, so
    # the call is judged on the real facts and denied (ADR-022).
    _, sandbox, runtime = gw
    resolver = DictContextResolver(
        store={"acct_1": {"fraud_flags": ["chargeback_risk"]}},
        key_param="account_id",
    )
    gateway = EnforcementGateway(runtime, sandbox, context_resolver=resolver)

    result = gateway.invoke(
        "issue_refund", {"amount": 1200, "account_id": "acct_1"}, "a", "s",
    )
    assert result.outcome == "blocked" and sandbox.executed_count == 0


def test_release_blocked_if_policy_changed_since_approval(gw, monkeypatch) -> None:
    gateway, sandbox, runtime = gw
    held = gateway.invoke("issue_refund", {"amount": 1200}, "a", "s")
    runtime.pipeline.decide_approval(held.request_id, *_OFFICER, decision="approve")

    # Simulate the policy being changed (authority revoked) between the grant
    # and the release: the current policy hash no longer matches the record's.
    monkeypatch.setattr(
        RuntimePipeline, "current_policy_hash",
        property(lambda self: "0" * 64),
    )
    released = gateway.release(
        held.request_id, "issue_refund", {"amount": 1200},
        held_action_id=held.action_id,
    )
    assert released.outcome == "blocked" and not released.executed
    assert sandbox.executed_count == 0
