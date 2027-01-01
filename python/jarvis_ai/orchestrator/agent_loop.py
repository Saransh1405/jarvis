"""Agent loop — LLM picks tools, orchestrator runs them, LLM answers."""

import json
import logging
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

from jarvis_ai.llm.agent_types import CUT_OFF, AgentTurn, ToolCall
from jarvis_ai.llm.base import LLMProvider
from jarvis_ai.llm import patience
from jarvis_ai.llm.messages import append_assistant_turn, append_tool_results, initial_messages
from jarvis_ai.policy.decisions import PolicyDecision
from jarvis_ai.policy.engine import PolicyEngine
from jarvis_ai.policy.policy import Tier
from jarvis_ai.policy.rules import ASK, choice, never
from jarvis_ai.observability.tool_log import (
    log_tool_confirm_required,
    log_tool_policy_denied,
)
from jarvis_ai.orchestrator.second_look import needs_look, second_look
from jarvis_ai.orchestrator.routing import (
    try_extract_calculator_expression,
    try_extract_save_note_content,
    try_extract_set_reminder_args,
)
from jarvis_ai.browser.providers import BrowserError
from jarvis_ai.tools.app_tools import waiting
from jarvis_ai.tools.base import NotPossible
from jarvis_ai.tools.browser_tools import drop_old_views
from jarvis_ai.tools.context import PendingActionsStore, ToolCallLogStore, ToolContext
from jarvis_ai.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

NO_MONEY = (
    "There is no money left for more actions. Don't use tools any more. Write the finished answer now from what you have, and say plainly what is missing."
)
DEFAULT_MAX_TURNS = 8  # find an email, read it, open its file, make a sheet, correct it, send it


@dataclass
class PendingAction:
    """A tool call blocked until the user confirms."""

    action_id: str | None
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str = ""  # why this is asked although the bot may do it by itself


@dataclass
class AgentResult:
    """Final outcome of the agent loop."""

    message: str
    tools_used: list[str] = field(default_factory=list)
    pending_action: PendingAction | None = None
    files: list[dict[str, Any]] = field(default_factory=list)  # what it made, for the user to open
    reports: list[dict[str, Any]] = field(default_factory=list)  # the live reports it made or changed


def _policy_denied_message(tool_name: str, turned_off: bool = False) -> str:
    if turned_off:
        return f"Error: the user has turned off '{tool_name}' for you. Tell them they can change it in Bots."
    return f"Error: tool '{tool_name}' is not allowed by policy."


def _needs_confirm_message(tool_name: str, action_id: str | None) -> str:
    if action_id:
        return (
            f"I need your approval before I can run `{tool_name}`. "
            f"Tap **Approve** below to continue (action `{action_id}`)."
        )
    return (
        f"I need your approval before I can run `{tool_name}`. "
        "Please sign in so the action can be stored for approval."
    )


async def _log_tool_call(
    logger: ToolCallLogStore | None,
    ctx: ToolContext,
    tool_name: str,
    arguments: dict[str, Any],
    result: str,
) -> None:
    if logger is None:
        return
    if not ctx.user_id:
        return
    await logger.log(ctx.user_id, tool_name, arguments, result)


async def _try_calculator_shortcut(
    user_message: str,
    registry: ToolRegistry,
    ctx: ToolContext,
    tool_logger: ToolCallLogStore | None,
) -> AgentResult | None:
    """Run calculator without LLM when the user message is clearly arithmetic."""
    expression = try_extract_calculator_expression(user_message)
    if not expression:
        return None
    if registry.get("calculator") is None:
        return None
    result = await registry.run("calculator", {"expression": expression}, ctx)
    await _log_tool_call(tool_logger, ctx, "calculator", {"expression": expression}, result)
    return AgentResult(
        message=f"{expression} = {result.strip()}",
        tools_used=["calculator"],
    )


async def _try_confirm_tool_shortcut(
    user_message: str,
    messages: list[dict[str, Any]],
    registry: ToolRegistry,
    ctx: ToolContext,
    pending_store: PendingActionsStore | None,
    conversation_id: str | None,
) -> AgentResult | None:
    """Start save_note / set_reminder confirm flow without relying on the LLM."""
    if not ctx.user_id or pending_store is None:
        return None

    def asks(tool_name: str) -> bool:  # otherwise the loop applies the user's rule
        return registry.get(tool_name) is not None and choice(ctx.rules, tool_name) in (None, ASK)

    note_content = try_extract_save_note_content(user_message)
    if note_content and asks("save_note"):
        return await _start_pending_tool(
            "save_note",
            {"content": note_content},
            messages,
            ctx,
            pending_store,
            conversation_id,
        )

    reminder_args = try_extract_set_reminder_args(user_message, timezone_name=ctx.timezone)
    if reminder_args and asks("set_reminder"):
        return await _start_pending_tool(
            "set_reminder",
            reminder_args,
            messages,
            ctx,
            pending_store,
            conversation_id,
        )

    return None


async def _start_pending_tool(
    tool_name: str,
    arguments: dict[str, Any],
    messages: list[dict[str, Any]],
    ctx: ToolContext,
    pending_store: PendingActionsStore,
    conversation_id: str | None,
) -> AgentResult:
    call_id = f"call_{uuid.uuid4().hex[:12]}"
    turn = AgentTurn(
        tool_calls=[
            ToolCall(id=call_id, name=tool_name, arguments=arguments),
        ]
    )
    append_assistant_turn(messages, turn)
    action_id = await pending_store.create(
        user_id=ctx.user_id or "",
        tool_call_id=call_id,
        tool_name=tool_name,
        arguments=arguments,
        messages=messages,
        conversation_id=conversation_id,
    )
    log_tool_confirm_required(ctx.user_id, tool_name, action_id)
    confirm_msg = _needs_confirm_message(tool_name, action_id)
    return AgentResult(
        message=confirm_msg,
        tools_used=[],
        pending_action=PendingAction(
            action_id=action_id,
            tool_call_id=call_id,
            tool_name=tool_name,
            arguments=arguments,
        ),
    )


async def _agent_loop(
    llm: LLMProvider,
    registry: ToolRegistry,
    messages: list[dict[str, Any]],
    ctx: ToolContext,
    tools_used: list[str],
    max_turns: int,
    policy: PolicyEngine,
    pending_store: PendingActionsStore | None,
    conversation_id: str | None,
    tool_logger: ToolCallLogStore | None,
    policy_override: set[str] | None = None,
) -> AgentResult:
    turned_off = never(ctx.rules)
    hidden = turned_off | ctx.hidden
    override = policy_override or set()

    waits = iter(patience.CHAT_WAITS)
    for _ in range(max_turns + bool(ctx.apps_to_open)):  # one more, since opening an app takes a turn
        schemas = registry.schemas_for_llm(hidden | waiting(ctx, messages))
        broke = ctx.broke is not None and ctx.broke()
        if broke:
            ctx.ran_out = True
            messages.append({"role": "user", "content": NO_MONEY})
        # Only the model is asked again. Tools that already ran don't run twice.
        turn: AgentTurn = await patience.patiently(lambda: llm.agent_turn(messages, schemas), chat_waits=waits)

        if broke and turn.wants_tools:
            return AgentResult(message=turn.text or "I couldn’t finish this.", tools_used=tools_used)
        if turn.wants_tools:
            append_assistant_turn(messages, turn)
            results: list[str] = []
            for index, call in enumerate(turn.tool_calls):
                if call.cut_off:
                    results.append(CUT_OFF)
                    continue
                tool = registry.get(call.name)
                if tool is not None and tool.interactive and ctx.browser is not None and await ctx.browser.held(ctx.task_id):
                    # The user took control, so whatever the bot wanted next becomes waiting for them.
                    call = ToolCall(id=call.id, name="browser_hand_over", arguments={"why": "You took control."})
                    turn.tool_calls[index] = call
                    function = {"name": call.name, "arguments": json.dumps(call.arguments)}
                    sent = messages[-1]["tool_calls"]
                    messages[-1]["tool_calls"] = [*sent[:index], {**sent[index], "function": function}, *sent[index + 1 :]]
                    tool = registry.get(call.name)
                # One yes covers one send: ALWAYS_CONFIRM tools ask again every time.
                skip_policy = (
                    call.name in override
                    and tool is not None
                    and tool.tier != Tier.ALWAYS_CONFIRM
                    and call.name not in turned_off
                )
                decision = (
                    PolicyDecision.ALLOW
                    if skip_policy
                    else policy.evaluate(tool, call.name, ctx.user_id, ctx.rules, call.arguments)
                )

                if decision == PolicyDecision.DENY:
                    log_tool_policy_denied(ctx.user_id, call.name)
                    results.append(_policy_denied_message(call.name, call.name in turned_off))
                    continue

                arguments, reason = call.arguments, ""
                if tool is not None and tool.prepare is not None:
                    try:
                        arguments = await tool.prepare(call.arguments, ctx)
                    except BrowserError as exc:
                        results.append(f"Error: {exc}")
                        continue
                    except NotPossible as exc:
                        results.append(str(exc))
                        continue

                if decision == PolicyDecision.ALLOW and needs_look(tool):
                    checker = await ctx.llm() if ctx.llm is not None else llm
                    reason = await second_look(checker, tool, arguments, ctx, messages)
                    if reason:
                        decision = PolicyDecision.NEEDS_CONFIRM

                if decision == PolicyDecision.NEEDS_CONFIRM:
                    # Keep results of calls that already ran and drop calls after this one, so
                    # every tool call in the saved messages has a result once this is approved.
                    messages[-1]["tool_calls"] = messages[-1]["tool_calls"][: index + 1]
                    append_tool_results(messages, turn.tool_calls[:index], results)
                    action_id: str | None = None
                    if pending_store is not None and ctx.user_id:
                        action_id = await pending_store.create(
                            user_id=ctx.user_id,
                            tool_call_id=call.id,
                            tool_name=call.name,
                            arguments=arguments,
                            messages=messages,
                            conversation_id=conversation_id,
                            reason=reason,
                        )
                    log_tool_confirm_required(ctx.user_id, call.name, action_id)
                    confirm_msg = _needs_confirm_message(call.name, action_id)
                    return AgentResult(
                        message=confirm_msg,
                        tools_used=tools_used,
                        pending_action=PendingAction(
                            action_id=action_id,
                            tool_call_id=call.id,
                            tool_name=call.name,
                            arguments=arguments,
                            reason=reason,
                        ),
                    )

                tools_used.append(call.name)
                result = await registry.run(call.name, call.arguments, ctx)
                await _log_tool_call(tool_logger, ctx, call.name, call.arguments, result)
                if ctx.handover is not None:
                    # Another bot does this part, which can take minutes. Its answer becomes the result of this call.
                    messages[-1]["tool_calls"] = messages[-1]["tool_calls"][: index + 1]
                    append_tool_results(messages, turn.tool_calls[:index], results)
                    ctx.handover |= {"messages": messages, "call": {"id": call.id, "name": call.name, "arguments": call.arguments}}
                    return AgentResult(message="", tools_used=tools_used)
                results.append(result)

            append_tool_results(messages, turn.tool_calls, results)
            drop_old_views(messages)
            continue

        if turn.text is not None:
            messages.append({"role": "assistant", "content": turn.text})
            return AgentResult(message=turn.text, tools_used=tools_used)

    return AgentResult(
        message="I could not complete that request.",
        tools_used=tools_used,
    )


async def run_agent_with_messages(
    llm: LLMProvider,
    registry: ToolRegistry,
    messages: list[dict[str, Any]],
    max_turns: int = DEFAULT_MAX_TURNS,
    policy: PolicyEngine | None = None,
    user_id: str | None = None,
    tool_ctx: ToolContext | None = None,
    conversation_id: str | None = None,
    pending_store: PendingActionsStore | None = None,
    tool_logger: ToolCallLogStore | None = None,
) -> AgentResult:
    """Run the tool-calling loop from an existing message list (includes system + history)."""
    engine = policy or PolicyEngine()
    ctx = tool_ctx or ToolContext(user_id=user_id)
    if user_id and ctx.user_id is None:
        ctx = replace(ctx, user_id=user_id)
    tools_used: list[str] = []
    return await _agent_loop(
        llm,
        registry,
        messages,
        ctx,
        tools_used,
        max_turns,
        engine,
        pending_store,
        conversation_id,
        tool_logger,
    )


async def run_agent(
    llm: LLMProvider,
    registry: ToolRegistry,
    user_message: str,
    max_turns: int = DEFAULT_MAX_TURNS,
    policy: PolicyEngine | None = None,
    user_id: str | None = None,
    tool_ctx: ToolContext | None = None,
    system_prompt: str | None = None,
    conversation_id: str | None = None,
    pending_store: PendingActionsStore | None = None,
    tool_logger: ToolCallLogStore | None = None,
    files: list[dict[str, Any]] | None = None,
) -> AgentResult:
    """Run the tool-calling agent loop from a new user message. files = what came with it, see llm/files.py."""
    engine = policy or PolicyEngine()
    ctx = tool_ctx or ToolContext(user_id=user_id)
    if user_id and ctx.user_id is None:
        ctx = replace(ctx, user_id=user_id)
    messages = initial_messages(user_message, system=system_prompt)
    tools_used: list[str] = []
    if files:  # the shortcuts only read the words
        messages[-1]["files"] = files
    else:
        shortcut = await _try_calculator_shortcut(user_message, registry, ctx, tool_logger)
        if shortcut is not None:
            return shortcut
        pending = await _try_confirm_tool_shortcut(
            user_message,
            messages,
            registry,
            ctx,
            pending_store,
            conversation_id,
        )
        if pending is not None:
            return pending
    return await _agent_loop(
        llm,
        registry,
        messages,
        ctx,
        tools_used,
        max_turns,
        engine,
        pending_store,
        conversation_id,
        tool_logger,
    )


async def resume_agent_with_answer(
    llm: LLMProvider,
    registry: ToolRegistry,
    messages: list[dict[str, Any]],
    call: ToolCall,
    answer: str,
    ctx: ToolContext,
    max_turns: int = DEFAULT_MAX_TURNS,
    policy: PolicyEngine | None = None,
    pending_store: PendingActionsStore | None = None,
    tool_logger: ToolCallLogStore | None = None,
) -> AgentResult:
    """Continue the agent loop once the other bot has answered the call that gave it work."""
    append_tool_results(messages, [call], [answer])
    return await _agent_loop(llm, registry, messages, ctx, [], max_turns, policy or PolicyEngine(), pending_store, None, tool_logger)


async def resume_agent_after_approval(
    llm: LLMProvider,
    registry: ToolRegistry,
    messages: list[dict[str, Any]],
    approved_call: ToolCall,
    ctx: ToolContext,
    max_turns: int = DEFAULT_MAX_TURNS,
    policy: PolicyEngine | None = None,
    pending_store: PendingActionsStore | None = None,
    conversation_id: str | None = None,
    tool_logger: ToolCallLogStore | None = None,
    note: str = "",
) -> AgentResult:
    """Continue the agent loop after a confirm-required tool was approved. note = for the model, beside what the tool said."""
    engine = policy or PolicyEngine()
    tools_used = [approved_call.name]
    ctx.approved = True
    try:
        result = await registry.run(approved_call.name, approved_call.arguments, ctx)
    finally:
        ctx.approved = False
    await _log_tool_call(tool_logger, ctx, approved_call.name, approved_call.arguments, result)
    append_tool_results(messages, [approved_call], [result + note])
    tool = registry.get(approved_call.name)
    if tool is not None and tool.final:
        messages.append({"role": "assistant", "content": result})
        return AgentResult(message=result, tools_used=tools_used)
    try:
        return await _agent_loop(
            llm,
            registry,
            messages,
            ctx,
            tools_used,
            max_turns,
            engine,
            pending_store,
            conversation_id,
            tool_logger,
            policy_override={approved_call.name},
        )
    except Exception:
        # The approved action already happened. Raising would offer it for approval again,
        # and a second yes would send the same email twice.
        logger.exception("follow-up after approved %s failed", approved_call.name)
        messages.append({"role": "assistant", "content": result})
        return AgentResult(message=result, tools_used=tools_used)
