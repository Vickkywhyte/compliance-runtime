#!/usr/bin/env python
"""Held-then-approved demo.

Shows the full human-in-the-loop path end to end: a high-stakes refund is
HELD for approval, a compliance officer APPROVES it, and the runtime then
reports the action as authorized. Every step writes a signed, hash-chained
record, and the chain is verified offline at the end.

Hermetic: runs against a temporary DB and key directory, so it is safe to run
from a fresh clone and leaves no state behind.

    python scripts/demo_held_then_approved.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from compliance_runtime.config.keys import set_keys_dir
from compliance_runtime.interception.sdk import ToolExecutor

_AGENT = "support_agent_v3"
_SESSION = "sess_demo"
_REVIEWER = "jane.doe"
_REVIEWER_ROLE = "compliance_officer"


def _line(label: str, value: object) -> None:
    print(f"  {label:<22}{value}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            with ToolExecutor.from_config(
                "configs/runtime.yaml", db_path=f"{tmp}/demo.db"
            ) as ex:
                print("STEP 1  Agent requests a high-stakes refund (EUR 1,200)")
                held = ex.execute(
                    action="issue_refund",
                    parameters={"amount": 1200, "currency": "EUR"},
                    agent_id=_AGENT,
                    session_id=_SESSION,
                    correlation_id="pay_REF_1200",
                )
                _line("disposition:", held.disposition)
                _line("reason:", held.reason)
                _line("approval request:", held.request_id)
                _line("expires at:", held.expires_at)
                if held.disposition != "require_approval":
                    print("UNEXPECTED: action was not held for approval")
                    return 1
                print("  -> action is HELD. The agent cannot proceed.\n")

                print(f"STEP 2  Compliance officer {_REVIEWER} reviews and approves")
                decision = ex.pipeline.decide_approval(
                    request_id=held.request_id,
                    actor_id=_REVIEWER,
                    actor_role=_REVIEWER_ROLE,
                    decision="approve",
                    rationale="Customer verified by phone; refund authorized.",
                )
                approval = ex.pipeline.get_approval(held.request_id)
                _line("decision:", decision.decision)
                _line("decided by:", f"{decision.actor_id} ({decision.actor_role})")
                _line("request state:", approval.state)
                print("  -> action is APPROVED. The agent may now proceed.\n")

                print("STEP 3  Evidence trail (signed + hash-chained)")
                records = ex.pipeline.all_action_records()
                for rec in records:
                    _line(
                        f"{rec.disposition}:",
                        f"action {rec.action_id[:12]}  hash {rec.current_hash[:12]}...",
                    )
                report = ex.pipeline.verify_chain()
                _line("chain integrity:", report.chain_integrity)
                _line("signatures valid:", report.signature_validity)

                ok = (
                    approval.state == "approved"
                    and report.chain_integrity
                    and report.signature_validity
                )
                print()
                print("PASS: held, approved, and the evidence chain verifies offline."
                      if ok else "FAIL: see output above.")
                return 0 if ok else 1
        finally:
            set_keys_dir(None)


if __name__ == "__main__":
    sys.exit(main())
