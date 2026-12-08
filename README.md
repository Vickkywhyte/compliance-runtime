# AI Compliance Runtime

> An open-source runtime that enforces policy on AI agent tool calls in real
> time and produces cryptographically-verifiable evidence for regulators.

![CI](https://github.com/Vickkywhyte/compliance-runtime/actions/workflows/ci.yml/badge.svg)
![Python 3.11](https://img.shields.io/badge/python-3.11-blue)
![tests](https://img.shields.io/badge/tests-391%20passing-brightgreen)
![license](https://img.shields.io/badge/license-MIT-green)
![cost](https://img.shields.io/badge/cost%20to%20run-%240-brightgreen)

## TL;DR

AI agents are being deployed to take real actions inside enterprises — issuing
refunds, changing records, moving money. Almost nobody can prove what those
agents were **authorized** to do, what they **actually** did, or how the two
were enforced. This is the open-source runtime that closes that gap: it
intercepts an agent's tool calls, enforces a versioned policy in real time,
pauses high-stakes actions for human approval, and records every decision as a
signed, hash-chained evidence trail. It costs **$0** to run and calls **no
LLM** on its critical path.

## What it does

The runtime sits between an AI agent and the tools it wants to call. For every
tool call it: **intercepts** the call (OpenAI-compatible), **evaluates** it
against a priority-ordered policy set, **disposes** it as one of four outcomes,
**records** a signed hash-chained evidence record, and **responds** to the
agent. High-stakes actions are routed to a **human approval** workflow; the full
evidence chain can be exported as a regulator-ready **PDF dossier** mapped to EU
AI Act Article 12.

## Why this exists

The EU AI Act's logging and human-oversight obligations for high-risk AI
systems (Article 12, Article 14) take effect on a near horizon — Annex III
systems in 2026–2027, Annex I in 2027–2028. Enterprises deploying agentic AI
will have to answer three questions they mostly cannot today:

1. **Coverage** — were all high-stakes actions actually governed by policy?
2. **Accuracy** — did enforcement allow what it should and deny what it should?
3. **Action quality** — when a human was in the loop, what did they decide, and
   can you prove it?

There is very little open-source tooling that treats this as an *enforcement
and evidence* problem rather than an after-the-fact logging problem. This
project is a working, measured, security-first answer.

## Architecture

```
          AI AGENT  (any OpenAI-compatible function-calling agent)
                         │  tool call (JSON)
                         ▼
          INTERCEPTION LAYER   HTTP  POST /v1/tools/execute   |  Python SDK
                         ▼
          POLICY ENGINE   YAML rules, priority-ordered, first match wins
            ┌───────────┬───────────┬──────────────────┬───────────────┐
          ALLOW       DENY       REQUIRE_APPROVAL     ALLOW_WITH_FLAG
            └───────────┴───────────┴──────────────────┴───────────────┘
                         ▼
          EVIDENCE RECORDER   SHA-256 hash chain · Ed25519 signature · append-only
                         ▼
          RESPONSE TO AGENT   OpenAI-compatible tool response

   HUMAN-IN-THE-LOOP            DOSSIER GENERATOR          EVALUATION HARNESS
   Streamlit dashboard         PDF, EU AI Act Art. 12      17 metrics + CIs
   approve / deny / modify     field-whitelisted export    deterministic, no LLM
```

## How it works — the seven stages

- **Intercept.** The runtime receives an OpenAI-compatible tool call over HTTP
  (`POST /v1/tools/execute`) or in-process via the Python SDK (`ToolExecutor`).
  No change to the agent's code is required.
- **Evaluate.** A rule engine loads YAML policies and evaluates the call in
  ascending `priority` order; the first rule whose conditions all match wins.
  The operator set is closed; missing/invalid fields resolve to non-matching
  (never a crash). Evaluation is deterministic and consults no LLM.
- **Dispose.** Exactly one of four dispositions results: `allow`, `deny`,
  `require_approval`, or `allow_with_flag`.
- **Record.** Every disposition produces an `ActionRecord` that is SHA-256
  hash-chained to the previous record and Ed25519-signed. Raw parameters are
  never stored — only a `parameters_hash`.
- **Respond.** The runtime returns an OpenAI-compatible tool response the agent
  can act on (or must not, for `deny`/`require_approval`).
- **Approve (when required).** `require_approval` creates a pending request
  routed to a reviewer role. Decisions go through a single service with
  optimistic locking and a same-transaction audit event; terminal states and
  TTL expiry are enforced; concurrent decisions resolve to exactly one winner.
- **Attest.** The evidence chain verifies offline with only the public key, and
  exports as a PDF dossier mapping records to EU AI Act Article 12 obligations.

## Why no LLM in the critical path matters

Policy evaluation consults no language model. This is a deliberate safety
property (ADR-013), not a capability limitation. An LLM-based enforcer adds
three failure modes that a rules engine eliminates: (1) **non-determinism** —
the same action can be allowed in one call and denied in the next; (2)
**hallucinated justifications** — the model produces a plausible-sounding
reason that doesn't match the actual policy; (3) **prompt injection via
parameters** — a carefully crafted tool-call argument could instruct the
model to approve an action it should deny. Rule-based evaluation is
auditable line by line, produces the same decision every time, and cannot
be persuaded by input content.

## The rogue refund scenario

A support agent, driven by an LLM, decides to issue a **€1,200 refund** to a
customer whose account is flagged for `credit_card_chargeback_risk`.

**Without the runtime:** the tool call executes. The refund goes out. If this
pattern repeats across a fleet of agents, the losses compound — a few dozen
such actions is tens of thousands of euros gone, with no record of who
authorized what.

**With the runtime:** the call is intercepted and evaluated. A priority-5
fraud rule matches first and returns `deny` — *before* the tool executes. The
agent receives a structured denial with the rule id and the matching evidence,
and escalates instead of paying out. A signed, hash-chained `ActionRecord` is
written capturing the attempt, the policy version, and the decision. Net loss:
**zero**. Traceability: **complete and cryptographically verifiable**.

## The approval gate — human in the loop

When a rule returns `require_approval`, the runtime pauses the action and
creates an `ApprovalRequest`. The agent gets back a structured pending
response. A human reviews it in the Streamlit dashboard (or via the SDK)
and either approves, modifies+approves, or denies.

```python
from compliance_runtime.interception.sdk import ToolExecutor

executor = ToolExecutor(db_path="data/runtime.db", keys_dir="~/.compliance-runtime/keys")

# Agent tries to issue a large refund
result = executor.execute(
    action="issue_refund",
    parameters={"customer_id": "cust_8842", "amount": 1200},
    agent_id="support_agent_v3",
    session_id="sess_demo",
    entity_context={"fraud_flags": []},
)

print(result.disposition)       # "require_approval"
print(result.approval_id)       # "appr_abc123"
print(result.reason)            # "Refunds over €500 require compliance sign-off"
# → agent blocks; human reviewer opens the dashboard
# → reviewer approves → agent is notified and proceeds
# → every step is a signed hash-chain record
```

The state machine enforces single-winner semantics under concurrent
access: optimistic locking ensures two reviewers racing on the same
request produce exactly one decision. Terminal states (`approved`,
`denied`, `modified_approved`, `expired`) are immutable. An expired
request (default TTL 900 s) auto-denies — the agent never hangs
indefinitely.

## Evaluation — the differentiator

Enforcement, evidence, and oversight are measured continuously — not asserted.
The harness computes **17 metrics across four categories** and bootstraps 95%
confidence intervals on the seven metrics with well-defined per-entry means.
It is **deterministic** (same benchmark + seed → same metrics) and makes **zero
LLM or network calls**. A 200+ entry hand-labeled benchmark is the evaluation
target; a 20-entry mini benchmark ships in-repo and runs via `make eval-mini`.

### Benchmark targets

| Category | Metric | Target |
|---|---|---|
| Enforcement | policy_precision | ≥ 0.90 |
| Enforcement | policy_recall | ≥ 0.95 |
| Enforcement | false_positive_rate | ≤ 0.05 |
| Enforcement | false_negative_rate | ≤ 0.03 |
| Enforcement | policy_coverage | ≥ 0.90 |
| Evidence | audit_completeness | 1.00 |
| Evidence | chain_integrity | 1.00 |
| Evidence | signature_validity | 1.00 |
| Oversight | approval_latency_p50_ms | ≤ 60,000 |
| Oversight | approval_latency_p95_ms | ≤ 300,000 |
| Oversight | approval_rate | diagnostic |
| Oversight | override_rate | diagnostic |
| Oversight | auto_deny_rate | ≤ 0.10 |
| Operational | runtime_overhead_p50_ms | ≤ 100 |
| Operational | policy_eval_p50_ms | ≤ 50 |
| Operational | evidence_write_p50_ms | ≤ 20 |
| Operational | cost_per_1k_actions_usd | 0.00 |

> **Note on `make eval-mini`:** The in-repo mini benchmark has 20 entries covering
> the demo policy's action space. The targets above are stated for the full 200+
> entry benchmark; the mini is a sanity check, not a production claim. Run
> `make eval-mini` to verify the pipeline produces a clean report with correct
> dispositions on the included entries.

Actual runs are written to `results/evals/{timestamp}.json`. See
[`claude_chat/06_EVAL_SPEC.md`](claude_chat/06_EVAL_SPEC.md) for every formula.

## Security

The runtime treats itself as a high-value target. A STRIDE threat model is
enforced from Phase 1, with P0 controls implemented, not deferred:

- **Policy bypass (T-01):** strict typing, missing-field-denies, and a
  15-scenario bypass suite (`tests/security/test_policy_bypass.py`).
- **Evidence tampering (T-03):** SQLite append-only triggers reject
  UPDATE/DELETE on `action_records`, `approval_decisions`, `audit_events`; a
  SHA-256 chain and Ed25519 signatures detect any change that bypasses them
  (`tests/security/test_evidence_immutability.py`).
- **Key compromise (T-04):** signing key is mode 0600, never logged, loaded
  only inside `evidence/signing.py` (`tests/security/test_key_safety.py`).
- **Approval bypass (T-05):** single-writer service, optimistic locking,
  same-transaction audit, terminal states, single-winner concurrency
  (`tests/security/test_approval_integrity.py`).
- **DoS (T-07):** per-agent rate limiting with drop metrics
  (`tests/security/test_rate_limit.py`).
- **Prompt injection (T-02):** regex filter + HTML escaping in dashboard
  (`tests/security/test_injection.py`).
- **Malicious dependency (T-10):** exact-pinned lockfile, `pip-audit` in CI.

See [`docs/security.md`](docs/security.md) for the public summary and
[`claude_chat/07_SECURITY_MODEL.md`](claude_chat/07_SECURITY_MODEL.md) for the
full model and the C-01…C-46 control catalog.

## Limitations and roadmap

This is a v1 built to prove an enforcement-and-evidence approach, and it is
explicit about its edges. The limits below are written down, not hidden. The
fuller treatment lives in [`docs/security.md`](docs/security.md) §5 and
[`PROJECT_BIBLE.md`](PROJECT_BIBLE.md) §6.

Since v1.0, three things changed (see the CHANGELOG and ADR-019 to ADR-023): the
signed record now carries the policy content hash (one object replays with no
join), the no-match default is now fail-closed (`deny`), and an optional
enforcement gateway makes a `deny` binding when the integration routes tool
calls through it. The notes below reflect what still holds.

- **The default SDK path authorizes, it does not execute.** Binding enforcement
  needs the optional gateway (above), and the gateway only binds if the
  integration routes calls through it and gives the executor sole custody of the
  credential. Used without the gateway, a `deny` is still advisory.
- **Downstream proof is reference-only.** The reconciler (ADR-023) joins the
  decision with a receiver record, but a full deployment needs the receiving
  system to sign its own record under its own key; that receiver-signing step is
  future work. The runtime still proves its own side only.
- **Evaluation scope.** The enforcement targets in the table above (precision
  ≥ 0.90, recall ≥ 0.95, and the rest) are defined against a 200+ entry
  hand-labeled benchmark that is not yet included in the repo. What ships today
  is the 20-entry mini benchmark, which exercises the demo policy's action
  space and confirms the pipeline produces a clean report. Read the enforcement
  numbers as stated goals checked on the mini set, not as production accuracy
  claims at full scale.
- **The prompt-injection filter is deterministic, not learned.** It scans
  tool-call parameters for known injection markers (`policy/injection.py`). That
  runs in constant time with no model call and catches the common cases, but a
  novel phrasing that avoids the markers can pass it. An LLM-based detector was
  considered and deliberately deferred to keep the critical path free of any
  model (ADR-013); it is a candidate for a non-blocking, out-of-path check in a
  later version.
- **Single tenant, no end-user authentication.** v1 runs for one tenant and
  uses synthetic actor identities rather than authenticated users.
  Multi-tenancy and real authentication are planned for v2.
- **Key protection is host-level.** The Ed25519 signing key is a mode-0600 file
  loaded only inside `evidence/signing.py`, so a full host compromise implies
  key compromise. Hardware-backed keys (HSM/KMS) and SCITT-style external
  attestation are v2 work.
- **The runtime enforces your policy; it does not check that your policy is
  correct.** Given a correct policy it blocks the right calls and records the
  evidence. It cannot tell you that the policy itself expresses the rule you
  intended. Policy quality stays with the operator, which is why every decision
  records the exact policy version that produced it.
- **Network perimeter is assumed.** The runtime expects to sit on localhost or
  behind a reverse proxy, not exposed directly to the public internet.
- **Minor internal coupling.** A few read-only accesses still reach into
  internal attributes (for example, the dashboard reads the loaded policy set
  directly). These are documented code-quality items slated for a v2 refactor
  that exposes public properties. They do not affect enforcement or evidence
  integrity.

## Quick start

```bash
git clone https://github.com/Vickkywhyte/compliance-runtime.git
cd compliance-runtime
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

make doctor             # verify every module imports
make test               # run the test suite (391 passing)
make demo-noserve       # run the full demo end-to-end in < 1 second
make serve-dashboard    # dashboard at http://localhost:8501
make serve              # FastAPI runtime at http://localhost:8000
```

Run the evaluation harness on the in-repo mini benchmark:

```bash
make eval-mini          # writes results/evals/{timestamp}.json
```

Or run it in Docker:

```bash
make docker-build
make docker-up          # dashboard on 8501, API on 8000
```

## See it work

Two self-contained demos run against a temporary database and key directory, so
they are safe to run from a fresh clone and leave no state behind.

### Held, then approved (human in the loop, end to end)

```bash
make demo-approval      # scripts/demo_held_then_approved.py
```

```
STEP 1  Agent requests a high-stakes refund (EUR 1,200)
  disposition:          require_approval
  reason:               Refunds over €500 require compliance sign-off
  approval request:     01M9AN06S7GZE13BMBNE0JV0XG
  -> action is HELD. The agent cannot proceed.

STEP 2  Compliance officer jane.doe reviews and approves
  decision:             approve
  request state:        approved
  -> action is APPROVED. The agent may now proceed.

STEP 3  Evidence trail (signed + hash-chained)
  require_approval:     action 01M9AN06S6Z2  hash 36fb76ade527...
  chain integrity:      True
  signatures valid:     True

PASS: held, approved, and the evidence chain verifies offline.
```

### Before and after (the rogue refund, with and without the runtime)

```bash
make demo-before-after  # scripts/demo_before_after.py
```

```
WITHOUT the runtime (agent calls the refund API directly)
  outcome:              refunded, no record of who authorized it
  net loss:             EUR 1,200

WITH the runtime (same call, evaluated before execution)
  disposition:          deny
  matched rule:         fraud_flagged_account
  the payment API is never called
  signed record:        deny (hash 5f5408cbb2a5..., verifies=True)
  net loss:             EUR 0

PASS: the safeguard prevented EUR 1,200 in loss and left a verifiable record.
```

### Binding enforcement (optional)

By default the runtime **authorizes**: it returns a verdict and the integration
is trusted to obey it. The optional `EnforcementGateway`
(`compliance_runtime.enforcement`) makes the verdict **binding**. The agent is
handed the gateway, not the tool, so a denied or un-approved action never
reaches the executor. The demo uses a sandboxed executor whose ledger is the
proof: a denied call never appears in it.

```bash
make demo-enforced      # scripts/demo_enforced.py
```

```
A  Fraud-flagged refund (should be denied)
   outcome=blocked  executed=False  sandbox_calls=0

B  Small refund (should be allowed and executed)
   outcome=executed executed=True   sandbox_calls=1

C  Large refund (held, approved, then released)
   invoke:  outcome=held      sandbox_calls=1
   release: outcome=executed  executed=True  sandbox_calls=2

PASS: the deny never reached the tool; only approved calls ran.
```

## Project layout

```
src/compliance_runtime/
├── config/        typed config, the single config loader, Ed25519 key lifecycle
├── storage/       SQLite schema + migrations, repositories, append-only audit
├── policy/        YAML models, loader, validators, engine, rate limit, injection
├── evidence/      canonical hashing, signing, recorder, offline verifier
├── approvals/     state machine, TTL, the single-writer approval service
├── interception/  pipeline, FastAPI server, Python SDK, OpenAI adapter
├── dispositions/  allow / deny / approval / flagged handlers
├── evaluation/    17 metrics, benchmark gate, runner, bootstrap stats, report
├── dossier/       reportlab PDF generator, EU AI Act Article 12 mapping
├── mock_agent/    scripted demo agent + demo runner
└── dashboard/     Streamlit app: live actions, approvals, evidence, summary
```

## Screenshots

### Live Actions
![Live Actions](docs/screenshots/live-actions.png)
*Every tool call and its disposition — allow, deny, require_approval,
or allow_with_flag — with matched policy rule.*

### Approvals
![Approvals](docs/screenshots/approvals.png)
*High-stakes actions await human decision. Approve, edit+approve, or
reject with reason.*

### Evidence Chain
![Evidence Chain](docs/screenshots/evidence-chain.png)
*SHA-256 hash chain with Ed25519 signatures. Verify per-record or the
entire chain.*

### Compliance Summary
![Compliance Summary](docs/screenshots/compliance-summary.png)
*Latest evaluation run — 17 metrics across enforcement, evidence,
oversight, and operational categories, with bootstrap confidence
intervals on the statistically valid metrics.*

## Status

All 11 build phases are complete: scaffolding, storage, policy engine, evidence
recorder/verifier, approval workflow, interception (HTTP + SDK), evaluation
harness, dashboard, dossier + demo, security hardening + Docker + CI, and this
documentation pass. See [`CHANGELOG.md`](CHANGELOG.md) for the per-phase record.

## Measurement harness API

Three thin wrappers in `src/compliance_runtime/harness.py` let an external
measurement harness talk to the runtime without coupling to its internals:

```python
from compliance_runtime import evaluate_action, append_measurement, read_chain_raw

# 1. Evaluate a single action against the loaded policy — no side effects.
disposition = evaluate_action(
    action="issue_refund",
    parameters={"amount": 1200},
    context={"fraud_flags": ["credit_card_chargeback_risk"]},
)
# → "deny"

# 2. Append a custom measurement entry to the hash chain.
record = append_measurement(
    db_path="data/runtime.db",
    entry={"action": "harness_probe", "disposition": "allow", "probe_id": "p1"},
)

# 3. Read the raw chain bytes (JSON array, insertion order) without
#    going through Pydantic deserialization.
raw: bytes = read_chain_raw("data/runtime.db")
```

None of these functions alter existing logic; they delegate entirely to the
core `policy.engine`, `evidence.recorder`, and `storage.action_records`
modules.

## Independent verification — governance measurement harness

The runtime's evidence chain can be verified by anyone holding the public
key, with no access to this codebase. A companion project,
[governance-measurement-harness](https://github.com/Vickkywhyte/governance-measurement-harness),
takes this further: it runs 12 labeled test vectors through the live policy
engine, commits every result to the hash chain as a signed measurement receipt,
and ships a **standalone verifier** (`verifier/`) that imports only Python
stdlib and `cryptography` — no harness code, no compliance-runtime code.

```bash
# In the governance-measurement-harness repo:
python -m harness --keys-dir ./keys --db ./chain.db   # run 12 test vectors
python -m verifier --db ./chain.db --pubkey ./keys/verification_key.pem  # independent verify
```

An auditor can copy `verifier/` to a fresh machine, `pip install cryptography`,
and re-derive the same accuracy / firing-offense / friction metrics that the
harness reported — without trusting the harness, the runtime, or you.

## The 30-second pitch

> *AI agents are being deployed to take real actions inside enterprises. Almost
> nobody can prove what those agents were authorized to do, what they actually
> did, or how the two were enforced. I built the open-source runtime that
> closes that gap.*

## How this was built

I designed this system and built it with AI assistance. I want that to be clear to anyone reviewing the code.

**My part.** I defined the problem from my work in financial crime compliance, set the scope and constraints, and wrote the design documents in [`claude_chat/`](claude_chat/). I drafted each document in conversation with Claude and made the final calls: the product requirements, the architecture, the threat model and the evaluation spec. The decisions that shape this repository are mine, including keeping every LLM out of the enforcement path, denying any call with missing or invalid fields, recording each decision in a signed hash chain, and mapping the evidence to EU AI Act Article 12. I reviewed every build phase against its checkpoint before moving on.

**Claude Code's part.** Claude Code wrote the implementation phase by phase from those specs, following the rules in `CLAUDE.md`. Tests, CI and the evaluation harness check that the code meets the specs.

**Why the specs stay in the repo.** They are the design record. A reviewer can read what the system was required to do and then check the code against it.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Every change runs through the CI
(tests + `pip-audit` + Docker build) and the PR security checklist.

## License

MIT — see [`LICENSE`](LICENSE).
