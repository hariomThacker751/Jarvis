"""
core/permissions.py
===============================================================================
Capability + policy model for autonomous actions.

v1 had ONE blunt lever: `allow_shell` (on/off). That is not enough for an
assistant that can publish, spend, and send messages on your behalf. This
module classifies every action by risk and returns a decision:

  AUTO    -> the agent proceeds silently (read-only / safe)
  NOTIFY  -> the agent proceeds, then tells you (mild side-effects)
  ASK     -> the agent PAUSES and waits for your decision (real impact)
  FORBID  -> never, regardless of anything (destructive ops)

The policy is data-driven (POLICY_TABLE) so it can later be tuned in a UI
without code changes. audit.py records every decision so the trust boundary
is inspectable.
===============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from . import models


@dataclass
class Decision:
    """The outcome of evaluating an action against policy."""
    policy: str                       # one of models.ApprovalDecision.*
    reason: str = ""
    category: str = "general"
    risk: str = "low"                 # low | medium | high | critical


# ===========================================================================
# Default policy table.
# Keyed by (capability, action). `*` is a wildcard.
# This is deliberately conservative: real side-effects ASK; reads AUTO.
# ===========================================================================
POLICY_TABLE: dict[tuple[str, str], str] = {
    # --- file/workspace (already sandboxed in agent_core) ---
    ("workspace", "read"):   models.ApprovalDecision.AUTO,
    ("workspace", "write"):  models.ApprovalDecision.NOTIFY,
    ("workspace", "list"):   models.ApprovalDecision.AUTO,

    # --- browser: navigation & reading are safe ---
    ("browser", "navigate"):   models.ApprovalDecision.AUTO,
    ("browser", "search"):     models.ApprovalDecision.AUTO,
    ("browser", "extract"):    models.ApprovalDecision.AUTO,
    ("browser", "screenshot"): models.ApprovalDecision.AUTO,
    ("browser", "open_app"):   models.ApprovalDecision.AUTO,
    ("browser", "type"):       models.ApprovalDecision.NOTIFY,
    ("browser", "click"):      models.ApprovalDecision.NOTIFY,

    # --- browser: anything that reaches the outside world ASKS ---
    ("browser", "publish"):  models.ApprovalDecision.ASK,
    ("browser", "submit"):   models.ApprovalDecision.ASK,
    ("browser", "apply"):    models.ApprovalDecision.ASK,    # job applications
    ("browser", "message"):  models.ApprovalDecision.ASK,    # send a message
    ("browser", "purchase"): models.ApprovalDecision.ASK,

    # --- media (local playback) ---
    ("media", "play"):   models.ApprovalDecision.AUTO,
    ("media", "stop"):   models.ApprovalDecision.AUTO,
    ("media", "volume"): models.ApprovalDecision.AUTO,

    # --- code execution ---
    ("exec", "python"):   models.ApprovalDecision.NOTIFY,
    ("exec", "http_get"): models.ApprovalDecision.AUTO,
    ("exec", "web_search"): models.ApprovalDecision.AUTO,

    # --- shell: the dangerous one. Always ASK by default; never AUTO. ---
    ("exec", "shell"):    models.ApprovalDecision.ASK,

    # --- memory / knowledge (internal) ---
    ("memory", "read"):   models.ApprovalDecision.AUTO,
    ("memory", "write"):  models.ApprovalDecision.AUTO,

    # --- tasks / notes (internal) ---
    ("task", "write"):    models.ApprovalDecision.AUTO,
    ("note", "write"):    models.ApprovalDecision.AUTO,
}

# Actions that are flat-out forbidden (matching v1's shell denylist intent).
FORBIDDEN_ACTIONS: set[tuple[str, str]] = {
    ("exec", "destructive"),
}

# Risk bands, for display only (drives icon/colour in the UI).
_RISK_BAND: dict[str, str] = {
    models.ApprovalDecision.AUTO: "low",
    models.ApprovalDecision.NOTIFY: "low",
    models.ApprovalDecision.ASK: "medium",
    models.ApprovalDecision.FORBID: "critical",
}


def _lookup(capability: str, action: str) -> Optional[str]:
    """Find the most specific matching policy."""
    if (capability, action) in POLICY_TABLE:
        return POLICY_TABLE[(capability, action)]
    if (capability, "*") in POLICY_TABLE:
        return POLICY_TABLE[(capability, "*")]
    if ("*", action) in POLICY_TABLE:
        return POLICY_TABLE[("*", action)]
    return None


def decide(capability: str, action: str) -> Decision:
    """Evaluate an action against the policy table.

    Default for unknown actions is ASK (fail safe): the assistant would rather
    pause than silently do something impactful we never classified.
    """
    if (capability, action) in FORBIDDEN_ACTIONS:
        return Decision(
            policy=models.ApprovalDecision.FORBID,
            reason="Action is on the forbidden list.",
            category=action, risk="critical",
        )
    policy = _lookup(capability, action)
    if policy is None:
        # Unknown action -> conservative ASK, surfaced so you can classify it.
        return Decision(
            policy=models.ApprovalDecision.ASK,
            reason=f"Unclassified action '{capability}.{action}' — ask to be safe.",
            category=action, risk="medium",
        )
    return Decision(
        policy=policy,
        category=action,
        risk=_RISK_BAND.get(policy, "medium"),
    )


# Convenience predicate used by the runtime to short-circuit forbidden calls.
def is_forbidden(capability: str, action: str) -> bool:
    return (capability, action) in FORBIDDEN_ACTIONS or \
        decide(capability, action).policy == models.ApprovalDecision.FORBID


def describe(decision: Decision, action_label: str) -> str:
    """Human-readable explanation of a decision, for audit + UI."""
    verb = {
        models.ApprovalDecision.AUTO: "Allowed automatically",
        models.ApprovalDecision.NOTIFY: "Allowed (will notify)",
        models.ApprovalDecision.ASK: "Needs your approval",
        models.ApprovalDecision.FORBID: "Forbidden",
    }.get(decision.policy, "Needs your approval")
    return f"{verb}: {action_label}. {decision.reason}".strip()
