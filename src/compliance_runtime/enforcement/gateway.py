"""The enforcement gateway: a binding chokepoint in front of a tool (ADR-021).

The core runtime only authorizes (ADR-013). On its own, a "deny" is advisory:
if the agent can reach the tool another way, the block is just a request. The
gateway closes that gap. The agent is handed the gateway, not the tool, so the
only route to the executor is through a runtime decision. A denied or
un-approved action never reaches the executor.

This is additive. The core runtime is unchanged and still only authorizes; the
gateway composes it with an executor. Nothing here calls an LLM.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from compliance_runtime.enforcement.context import ContextResolver
from compliance_runtime.enforcement.executor import Executor
from compliance_runtime.interception.sdk import ToolExecutor

# Dispositions that authorize execution. deny and require_approval do not.
_EXECUTABLE = frozenset({"allow", "allow_with_flag"})


@dataclass
class GatewayResult:
    """What the gateway did with a call."""

    outcome: str  # "executed" | "blocked" | "held"
    disposition: str  # the runtime disposition that produced the outcome
    executed: bool
    action_id: str | None = None
    request_id: str | None = None
    reason: str | None = None
    result: dict[str, Any] | None = None


class EnforcementGateway:
    """Single path from an agent to a tool.

    Authorizes through the runtime, then reaches the executor only on an
    authorized decision. ``invoke`` handles the first decision; ``release``
    executes a held action after a human approves it, re-checking the policy
    first.
    """

    def __init__(
        self,
        runtime: ToolExecutor,
        executor: Executor,
        context_resolver: ContextResolver | None = None,
    ) -> None:
        self._runtime = runtime
        self._executor = executor
        self._resolver = context_resolver

    def invoke(
        self,
        action: str,
        parameters: dict[str, Any],
        agent_id: str,
        session_id: str,
        *,
        entity_context: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> GatewayResult:
        """Authorize a call, and execute it only if the runtime allows.

        When a context resolver is configured, the call is judged on the
        facts the resolver fetches, not on caller-supplied context (ADR-022).
        """
        judged_context = (
            self._resolver.resolve(action, parameters)
            if self._resolver is not None
            else entity_context
        )
        resp = self._runtime.execute(
            action=action,
            parameters=parameters,
            agent_id=agent_id,
            session_id=session_id,
            entity_context=judged_context,
            correlation_id=correlation_id,
        )
        if resp.disposition in _EXECUTABLE:
            result = self._executor.execute(action, parameters)
            return GatewayResult(
                outcome="executed", disposition=resp.disposition, executed=True,
                action_id=resp.action_id, reason=resp.reason, result=result,
            )
        if resp.disposition == "require_approval":
            return GatewayResult(
                outcome="held", disposition=resp.disposition, executed=False,
                action_id=resp.action_id, request_id=resp.request_id,
                reason=resp.reason,
            )
        # deny (or any non-executable outcome): the executor is never reached.
        return GatewayResult(
            outcome="blocked", disposition=resp.disposition, executed=False,
            action_id=resp.action_id, reason=resp.reason,
        )

    def release(
        self,
        request_id: str,
        action: str,
        parameters: dict[str, Any],
        *,
        held_action_id: str,
    ) -> GatewayResult:
        """Execute a held action after approval, re-bound to the policy hash.

        The call executes only if the approval is granted and the policy set is
        unchanged since the action was held. If the policy moved between the
        grant and the release, the authority behind the approval may have been
        revoked, so the gateway refuses and the executor is not reached. This
        closes the revoke-between-approval-and-release gap, using the policy
        hash now carried on the signed record (ADR-019).
        """
        approval = self._runtime.pipeline.get_approval(request_id)
        if approval is None or approval.state != "approved":
            return GatewayResult(
                outcome="held", disposition="require_approval", executed=False,
                action_id=held_action_id, request_id=request_id,
                reason="approval not granted",
            )

        held = self._runtime.pipeline.get_action_record(held_action_id)
        policy_at_grant = held.policy_hash if held else ""
        if policy_at_grant != self._runtime.pipeline.current_policy_hash:
            return GatewayResult(
                outcome="blocked", disposition="deny", executed=False,
                action_id=held_action_id, request_id=request_id,
                reason="policy changed since approval; refusing stale authority",
            )

        result = self._executor.execute(action, parameters)
        return GatewayResult(
            outcome="executed", disposition="require_approval", executed=True,
            action_id=held_action_id, request_id=request_id,
            reason="approved and released", result=result,
        )


def _self_test() -> None:
    """A deny blocks the executor; an allow reaches it."""
    import tempfile
    from pathlib import Path

    from compliance_runtime.config.keys import set_keys_dir
    from compliance_runtime.enforcement.executor import SandboxedExecutor

    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            with ToolExecutor.from_config(
                "configs/runtime.yaml", db_path=f"{tmp}/t.db"
            ) as runtime:
                sandbox = SandboxedExecutor()
                gateway = EnforcementGateway(runtime, sandbox)

                denied = gateway.invoke(
                    "issue_refund", {"amount": 1200}, "a", "s",
                    entity_context={"fraud_flags": ["x"]},
                )
                assert denied.outcome == "blocked" and not denied.executed
                assert sandbox.executed_count == 0  # the block held

                allowed = gateway.invoke("issue_refund", {"amount": 100}, "a", "s")
                assert allowed.outcome == "executed" and allowed.executed
                assert sandbox.executed_count == 1
        finally:
            set_keys_dir(None)
    print("enforcement.gateway self-test: PASS")


if __name__ == "__main__":
    _self_test()
