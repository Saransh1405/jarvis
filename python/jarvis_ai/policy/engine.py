"""Policy engine — decides if a tool may run before execution."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from jarvis_ai.policy.decisions import PolicyDecision
from jarvis_ai.policy.policy import Tier
from jarvis_ai.policy.rules import ALLOW, ASK, NEVER, choice

if TYPE_CHECKING:  # tools use the policy, so not at run time
    from jarvis_ai.tools.base import Tool


class PolicyEngine:
    """
    Evaluates tool tier against policy rules.

    Tier semantics (mirrors go/internal/policy/policy.go):
    - SAFE: run immediately
    - CONFIRM_REQUIRED / ALWAYS_CONFIRM: block until user approves (Phase 2.7)
    - unknown tool: deny
    - confirm-tier tools require a user_id (no anonymous writes)
    - the user's own rule for the bot (allow, ask, never) comes before the tier
    - a tool can still ask for some arguments when the rule is allow (Tool.always_ask), such as files in an email
    """

    def evaluate(
        self,
        tool: Tool | None,
        tool_name: str,
        user_id: str | None = None,
        rules: dict[str, str] | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        if tool is None:
            return PolicyDecision.DENY

        picked = choice(rules, tool_name)
        if picked == NEVER:
            return PolicyDecision.DENY
        if picked == ALLOW and user_id:
            must_ask = tool.always_ask is not None and tool.always_ask(arguments or {})
            return PolicyDecision.NEEDS_CONFIRM if must_ask else PolicyDecision.ALLOW
        if picked == ASK and user_id:
            return PolicyDecision.NEEDS_CONFIRM

        if tool.tier == Tier.SAFE:
            return PolicyDecision.ALLOW

        if tool.tier in (Tier.CONFIRM_REQUIRED, Tier.ALWAYS_CONFIRM):
            if not user_id:
                return PolicyDecision.DENY
            return PolicyDecision.NEEDS_CONFIRM

        return PolicyDecision.DENY
