"""The standalone demo scripts run clean and exit 0.

These guard the README's "See it work" commands so they cannot rot: if a
demo stops demonstrating its disposition (held-then-approved, or deny on the
rogue refund), the script returns non-zero and the test fails.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load(name: str):
    path = _SCRIPTS / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_held_then_approved_demo_exits_zero() -> None:
    module = _load("demo_held_then_approved.py")
    assert module.main() == 0


def test_before_after_demo_exits_zero() -> None:
    module = _load("demo_before_after.py")
    assert module.main() == 0


def test_enforced_demo_exits_zero() -> None:
    module = _load("demo_enforced.py")
    assert module.main() == 0
