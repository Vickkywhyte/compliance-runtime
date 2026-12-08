"""The policy content hash is folded into the signed action record (ADR-019).

One record now proves both the decision and the exact policy it was decided
under, so an auditor needs no join to the evaluation table to replay it. These
tests show the hash is populated, stable for a given policy, and part of the
hashed payload (tampering with it breaks verification).
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from compliance_runtime.config.keys import set_keys_dir
from compliance_runtime.evidence.verifier import EvidenceVerifier
from compliance_runtime.interception.sdk import ToolExecutor

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


@pytest.fixture()
def executor() -> Iterator[ToolExecutor]:
    with tempfile.TemporaryDirectory() as tmp:
        set_keys_dir(Path(tmp) / "keys")
        try:
            ex = ToolExecutor.from_config("configs/runtime.yaml", db_path=f"{tmp}/t.db")
            yield ex
            ex.close()
        finally:
            set_keys_dir(None)


def test_policy_hash_is_recorded_and_stable(executor: ToolExecutor) -> None:
    for amount in (100, 250):
        executor.execute(
            action="issue_refund", parameters={"amount": amount},
            agent_id="a", session_id="s",
        )
    records = executor.pipeline.all_action_records()
    hashes = {r.policy_hash for r in records}

    # Every record carries a full SHA-256 content hash, identical across the
    # run because the policy set did not change.
    assert len(hashes) == 1
    assert _HEX64.match(next(iter(hashes)))


def test_policy_hash_is_in_the_signed_payload(executor: ToolExecutor) -> None:
    executor.execute(
        action="issue_refund", parameters={"amount": 100},
        agent_id="a", session_id="s",
    )
    record = executor.pipeline.all_action_records()[-1]
    assert executor.pipeline.verify_chain().chain_integrity

    # Flip the policy hash on the record and re-verify: because policy_hash is
    # part of the hashed payload, the recomputed hash no longer matches.
    tampered = record.model_copy(update={"policy_hash": "0" * 64})
    verifier = EvidenceVerifier(executor.pipeline._action_records)
    report = verifier.verify_records([tampered], anchor_previous=record.previous_hash)
    assert report.chain_integrity is False
