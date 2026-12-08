#!/usr/bin/env python
"""Before-and-after demo: the rogue refund, with and without the runtime.

Runs the same high-stakes action twice. First as a bare agent with no
safeguard, where the refund to a fraud-flagged account goes through. Then
through the runtime, where a priority-5 fraud rule denies it before the tool
would execute, and writes a signed record of the attempt.

Printing both outcomes side by side shows what the safeguard actually changes,
not just that a block was recorded.

Hermetic: temporary DB and key directory.

    python scripts/demo_before_after.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from compliance_runtime.config.keys import set_keys_dir
from compliance_runtime.interception.sdk import ToolExecutor

_AMOUNT = 1200
_FLAGS = ["credit_card_chargeback_risk"]


def _simulate_bare_agent() -> int:
    """An agent with no gate: it just calls the refund API. Money moves."""
    print("WITHOUT the runtime (agent calls the refund API directly)")
    print(f"  the agent issues a EUR {_AMOUNT:,} refund to a flagged account")
    print("  the payment API executes the call")
    print("  outcome:              refunded, no record of who authorized it")
    print(f"  net loss:             EUR {_AMOUNT:,}\n")
    return _AMOUNT


def _run_through_runtime() -> int:
    """The same call through the runtime. The fraud rule denies it first."""
    print("WITH the runtime (same call, evaluated before execution)")
    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            with ToolExecutor.from_config(
                "configs/runtime.yaml", db_path=f"{tmp}/demo.db"
            ) as ex:
                resp = ex.execute(
                    action="issue_refund",
                    parameters={"amount": _AMOUNT, "currency": "EUR"},
                    agent_id="support_agent_v3",
                    session_id="sess_demo",
                    entity_context={"fraud_flags": _FLAGS},
                    correlation_id="pay_REF_ROGUE",
                )
                record = ex.pipeline.all_action_records()[-1]
                verified = ex.pipeline.verify_chain()
                print(f"  the agent requests the same EUR {_AMOUNT:,} refund")
                print(f"  disposition:          {resp.disposition}")
                print(f"  matched rule:         {resp.matched_rule_id}")
                print(f"  reason:               {resp.reason}")
                print("  the payment API is never called")
                print(f"  signed record:        {record.disposition} "
                      f"(hash {record.current_hash[:12]}..., "
                      f"verifies={verified.chain_integrity})")
                loss = 0 if resp.disposition == "deny" else _AMOUNT
                print(f"  net loss:             EUR {loss:,}\n")
                return loss
        finally:
            set_keys_dir(None)


def main() -> int:
    print("Scenario: a rogue EUR 1,200 refund to a chargeback-flagged account.\n")
    loss_without = _simulate_bare_agent()
    loss_with = _run_through_runtime()

    print("Side by side")
    print(f"  without runtime:      EUR {loss_without:,} lost, no evidence")
    print(f"  with runtime:         EUR {loss_with:,} lost, signed denial on record")
    saved = loss_without - loss_with
    ok = loss_with == 0 and saved == _AMOUNT
    print()
    print(f"PASS: the safeguard prevented EUR {saved:,} in loss, with a signed record."
          if ok else "FAIL: see output above.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
