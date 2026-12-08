"""Optional enforcement layer (ADR-021).

The core runtime only authorizes (ADR-013). This package adds an optional
chokepoint, the :class:`EnforcementGateway`, which composes the authorize-only
runtime with an :class:`Executor` so that a denied action never reaches the
tool. It is additive: importing it changes nothing about the core runtime, and
nothing here calls an LLM.
"""

from __future__ import annotations

from compliance_runtime.enforcement.context import (
    ContextResolver,
    DictContextResolver,
)
from compliance_runtime.enforcement.executor import Executor, SandboxedExecutor
from compliance_runtime.enforcement.gateway import EnforcementGateway, GatewayResult
from compliance_runtime.enforcement.reconcile import (
    ReceiverRecord,
    ReconcileResult,
    reconcile,
)

__all__ = [
    "EnforcementGateway",
    "GatewayResult",
    "Executor",
    "SandboxedExecutor",
    "ContextResolver",
    "DictContextResolver",
    "ReceiverRecord",
    "ReconcileResult",
    "reconcile",
]
