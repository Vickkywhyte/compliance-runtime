"""Context resolvers: fetch the facts the policy judges on (ADR-022).

The core runtime judges on the ``entity_context`` it is given, which in the
plain SDK comes from the caller. An agent that omits an inconvenient fact (a
fraud flag, say) would be judged on a clean context. A resolver closes that:
the gateway asks the resolver for the authoritative context and judges on that
instead of trusting the caller.

This is deterministic and LLM-free. :class:`DictContextResolver` is a reference
backed by an in-memory trusted store; a production resolver would call the
system of record (a fraud service, a ledger) behind the same interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ContextResolver(ABC):
    """Supplies the authoritative facts for a call, independent of the caller."""

    @abstractmethod
    def resolve(
        self, action: str, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        """Return the trusted entity context to judge this call on."""
        raise NotImplementedError


class DictContextResolver(ContextResolver):
    """Reference resolver: trusted facts keyed by an identifier in parameters.

    ``key_param`` names the parameter that identifies the entity (e.g.
    ``account_id``); ``store`` maps that identifier to its authoritative facts.
    An unknown entity resolves to an empty context, which, with the fail-closed
    default (ADR-020), still cannot slip past an action that needs a rule.
    """

    def __init__(
        self, store: dict[str, dict[str, Any]], key_param: str = "account_id"
    ) -> None:
        self._store = store
        self._key_param = key_param

    def resolve(self, action: str, parameters: dict[str, Any]) -> dict[str, Any]:
        identifier = parameters.get(self._key_param)
        return dict(self._store.get(identifier, {}))
