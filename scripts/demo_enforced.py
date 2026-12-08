#!/usr/bin/env python
"""Enforcement gateway demo: the block actually holds.

Unlike the authorize-only path, the gateway is the single route to the tool.
The executor here is a sandbox that records every call it actually runs, so the
ledger is proof: a denied action never appears in it. Shows a denied refund
(nothing moves), an allowed refund (executed), and a held refund that executes
only after a human approves it.

Hermetic: temporary DB and key directory.

    python scripts/demo_enforced.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from compliance_runtime.config.keys import set_keys_dir
from compliance_runtime.enforcement.executor import SandboxedExecutor
from compliance_runtime.enforcement.gateway import EnforcementGateway
from compliance_runtime.interception.sdk import ToolExecutor

_OFFICER = ("jane.doe", "compliance_officer")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            with ToolExecutor.from_config(
                "configs/runtime.yaml", db_path=f"{tmp}/demo.db"
            ) as runtime:
                sandbox = SandboxedExecutor()
                gateway = EnforcementGateway(runtime, sandbox)

                print("A  Fraud-flagged refund (should be denied)")
                a = gateway.invoke(
                    "issue_refund", {"amount": 1200}, "agent", "sess",
                    entity_context={"fraud_flags": ["chargeback_risk"]},
                )
                print(f"   outcome={a.outcome}  executed={a.executed}  "
                      f"sandbox_calls={sandbox.executed_count}\n")

                print("B  Small refund (should be allowed and executed)")
                b = gateway.invoke("issue_refund", {"amount": 100}, "agent", "sess")
                print(f"   outcome={b.outcome}  executed={b.executed}  "
                      f"sandbox_calls={sandbox.executed_count}\n")

                print("C  Large refund (held, approved, then released)")
                held = gateway.invoke("issue_refund", {"amount": 1200}, "agent", "sess")
                print(f"   invoke:  outcome={held.outcome}  "
                      f"sandbox_calls={sandbox.executed_count}")
                runtime.pipeline.decide_approval(
                    held.request_id, *_OFFICER, decision="approve"
                )
                rel = gateway.release(
                    held.request_id, "issue_refund", {"amount": 1200},
                    held_action_id=held.action_id,
                )
                print(f"   release: outcome={rel.outcome}  executed={rel.executed}  "
                      f"sandbox_calls={sandbox.executed_count}\n")

                print("Sandbox ledger (only authorized calls ran):")
                for entry in sandbox.ledger:
                    print(f"   {entry['action']} {entry['parameters']}")

                ok = (
                    a.outcome == "blocked"
                    and b.outcome == "executed"
                    and rel.outcome == "executed"
                    and sandbox.executed_count == 2
                )
                print()
                print("PASS: the deny never reached the tool; only approved calls ran."
                      if ok else "FAIL: see output above.")
                return 0 if ok else 1
        finally:
            set_keys_dir(None)


if __name__ == "__main__":
    sys.exit(main())
