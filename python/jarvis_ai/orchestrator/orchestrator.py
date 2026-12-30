import json
import re
from collections.abc import AsyncIterator
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Any, Protocol

from jarvis_ai.actions.edit import EditError, editable, with_edits
from jarvis_ai.apps.catalog import ask_words, title as app_title
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots import MAIN, Bot, BotUnavailable, bot_prompt
from jarvis_ai.config.settings import Settings
from jarvis_ai.conversations.history import (
    apply_pending_confirm_to_messages,
    llm_message_to_stored,
    stored_messages_to_llm,
    tool_calls_metadata_for_pending,
)
from jarvis_ai.google import NO_WAITING, google_prompt
from jarvis_ai.memory.extraction import extract_chat_facts
from jarvis_ai.memory.helpers import store_extracted_facts
from jarvis_ai.memory.rank import render_memory_block
from jarvis_ai.memory.recall import recall
from jarvis_ai.memory.schedule import enqueue_memory_extract, learns_from_conversations
from jarvis_ai.memory.summary import maybe_roll_summary
from jarvis_ai.observability.tool_log import log_agent_tools_summary
from jarvis_ai.observability.usage_meter import UsageMeter
from jarvis_ai.llm.agent_types import ToolCall
from jarvis_ai.llm.base import DEFAULT_SYSTEM_PROMPT, LLMProvider, ModelKeyError
from jarvis_ai.llm.errors import BUSY, explain_model_error
from jarvis_ai.llm.files import files_open
from jarvis_ai.llm.factory import create_llm_provider
from jarvis_ai.llm.patience import is_busy
from jarvis_ai.llm.usage import bind_usage, usage_scope
from jarvis_ai.model_keys import llm_for
from jarvis_ai.orchestrator.agent_loop import (
    AgentResult,
    PendingAction,
    resume_agent_after_approval,
    run_agent,
    run_agent_with_messages,
    _try_calculator_shortcut,
    _try_confirm_tool_shortcut,
)
from jarvis_ai.policy.engine import PolicyEngine
from jarvis_ai.policy.rules import NEVER, always_problem, choice
from jarvis_ai.tools.app_tools import apps_prompt
from jarvis_ai.tools.context import (
    MemoryStore,
    NotesStore,
    PendingActionsStore,
    RemindersStore,
    ToolCallLogStore,
    ToolContext,
)
from jarvis_ai.tools.file_tools import files_prompt
from jarvis_ai.tools.report_tools import REPORTS_PROMPT
from jarvis_ai.tools.registry import ToolRegistry, build_default_registry
from jarvis_ai.user_settings.formatting import coming_days, format_datetime_local, now_local_iso
from jarvis_ai.user_settings.models import UserSettings
from jarvis_ai.user_settings.repository import UserSettingsStore
from jarvis_ai.browser import BROWSER_IN_CHAT
from jarvis_ai.web import WEB_PROMPT

HISTORY_MESSAGE_LIMIT = 40
SUMMARY_VERBATIM = 8
PENDING_ACTION_TTL = timedelta(hours=24)
STUB_CONVERSATION = "conv-stub"  # used when chats aren't stored; a bot's id may follow
_accessed_ids: ContextVar[list[str] | None] = ContextVar("jarvis_memory_accessed", default=None)


def _action_expired(created_at: datetime, now: datetime | None = None) -> bool:
    moment = now or datetime.now(timezone.utc)
    created = created_at if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc)
    return moment - created.astimezone(timezone.utc) > PENDING_ACTION_TTL

_MEMORY_STOP_WORDS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "about",
        "did",
        "you",
        "tell",
        "that",
        "this",
        "have",
        "with",
        "from",
        "your",
        "the",
    }
)


def _memory_search_terms(user_message: str) -> list[str]:
    terms: list[str] = []
    stripped = user_message.strip()
    if stripped:
        terms.append(stripped)
    for word in re.findall(r"[A-Za-z0-9']+", stripped):
        lower = word.lower()
        if len(word) >= 4 and lower not in _MEMORY_STOP_WORDS:
            terms.append(word)
    return terms


_ACTION_ID = re.compile(r"\(action `([0-9a-f-]{36})`\)")  # as _needs_confirm_message writes it


class ConversationsStore(Protocol):
    async def create_conversation(self, user_id: str) -> str: ...

    async def get_conversation(self, user_id: str, conversation_id: str) -> Any | None: ...

    async def append_message(
        self,
        user_id: str,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None: ...

    async def list_messages(
        self, user_id: str, conversation_id: str, limit: int = 100
    ) -> list[Any]: ...

    async def list_conversations(
        self, user_id: str, limit: int = 20, bot_id: str | None = None
    ) -> list[Any]: ...


class Orchestrator:
    """Chat orchestrator — runs the LLM tool-calling agent loop."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm: LLMProvider | None = None,
        tools: ToolRegistry | None = None,
        policy: PolicyEngine | None = None,
        notes: NotesStore | None = None,
        reminders: RemindersStore | None = None,
        memory: MemoryStore | None = None,
        pending_actions: PendingActionsStore | None = None,
        tool_logger: ToolCallLogStore | None = None,
        conversations: ConversationsStore | None = None,
        user_settings: UserSettingsStore | None = None,
        jobs=None,
        usage_meter: UsageMeter | None = None,
        google=None,
        model_keys=None,
        web=None,
        billing=None,
        bots=None,
        findings=None,
        skills=None,
        browsers=None,
        vault=None,
        bot_chat=None,
        apps=None,
        files=None,
        reports=None,
    ) -> None:
        self._settings = settings or Settings()
        self._llm = llm or create_llm_provider(self._settings, usage_meter)
        self._tools = tools or build_default_registry(
            google=google is not None, web=web is not None, bots=bot_chat is not None, files=files is not None,
            images=files is not None and files.images is not None, videos=files is not None and files.videos is not None, reports=reports is not None, vault=vault is not None,
            apps=apps.apps if apps is not None else (),
        )
        self._policy = policy or PolicyEngine()
        self._notes = notes
        self._reminders = reminders
        self._memory = memory
        self._pending_actions = pending_actions
        self._tool_logger = tool_logger
        self._conversations = conversations
        self._user_settings = user_settings
        self._jobs = jobs
        self._google = google
        self._model_keys = model_keys
        self._web = web
        self._billing = billing
        self._bots = bots
        self._skills = skills
        self._findings = findings
        self._browsers = browsers
        self._vault = vault
        self._bot_chat = bot_chat
        self._apps = apps
        self._files = files
        self._reports = reports

    @property
    def llm(self) -> LLMProvider:
        """The server's own model. Requests use _llm_for, which prefers the user's."""
        return self._llm

    @property
    def tools(self) -> ToolRegistry:
        return self._tools

    @property
    def conversations(self) -> ConversationsStore | None:
        return self._conversations

    async def _llm_for(self, user_id: str | None) -> LLMProvider:
        return await llm_for(self._model_keys, user_id, self._llm)

    async def _take_message(self, user_id: str | None):
        """Count this message toward the user's plan. Raises PlanLimitError at the limit."""
        return await self._billing.take(user_id, "message") if self._billing is not None else None

    async def _give_back(self, ticket) -> None:
        if ticket is not None:
            await self._billing.give_back(ticket)

    async def _bot_for(self, user_id: str | None, conversation_id: str | None, bot_id: str | None = None) -> Bot:
        """Who answers. A chat stays with the bot it was started with, whatever the request says."""
        if self._bots is None or not user_id:
            return MAIN
        if conversation_id and self._uses_persistence():
            conv = await self._conversations.get_conversation(user_id, conversation_id)
            if conv is None:
                raise LookupError("conversation not found")
            bot_id = conv.bot_id
        elif conversation_id and conversation_id.startswith(STUB_CONVERSATION):
            bot_id = conversation_id.removeprefix(STUB_CONVERSATION).lstrip(":") or None
        return await self._bots.ready(user_id, bot_id)

    def _memory_for(self, bot: Bot):
        return self._memory.for_bot(bot.scope) if bot.scope and self._memory is not None else self._memory

    def _uses_persistence(self) -> bool:
        return self._conversations is not None

    async def _user_settings_for(self, user_id: str | None) -> UserSettings:
        if not user_id or self._user_settings is None:
            return UserSettings()
        return await self._user_settings.get(user_id)

    async def _open_files(self, user_id: str | None, messages: list[dict[str, Any]], llm: LLMProvider):
        """Use as `with await ...`: the model can read the files these messages name until it ends."""
        found = await self._files.open_for(user_id, messages, pdfs=llm.reads_pdfs) if self._files is not None else {}
        return files_open(found)

    def _hidden(self, bot: Bot) -> frozenset[str]:
        if self._bot_chat is None:
            return frozenset()
        # change_bot also stops routines, and shows the user first.
        instead = {"pause_routine"} if choice(bot.rules, "change_bot") != NEVER else set()
        return frozenset(instead | ({"create_bot"} if bot.scope else set()))

    def _tool_context(self, user_id: str | None, timezone: str = "UTC", bot: Bot = MAIN) -> ToolContext:
        return ToolContext(
            user_id=user_id,
            timezone=timezone,
            notes=self._notes,
            reminders=self._reminders,
            memory=self._memory_for(bot),
            jobs=self._jobs,
            google=self._google,
            web=self._web,
            files=self._files if user_id else None,
            reports=self._reports if user_id else None,
            billing=self._billing,
            skills=self._skills,
            findings=self._findings,
            bot_scope=bot.scope,
            rules=bot.rules,
            job=bot.job,
            hidden=self._hidden(bot),
            bot_chat=self._bot_chat,
            llm=partial(self._llm_for, user_id),
        )

    async def _with_apps(self, ctx: ToolContext) -> ToolContext:
        """Adds the bot's connected apps, and the saved logins and keys it may use."""
        if self._vault is not None:
            saved = await self._vault.for_bot(ctx.user_id, ctx.bot_scope, browser=False)
            ctx.vault, ctx.vault_prompt, ctx.hidden = self._vault, saved.prompt, ctx.hidden | saved.hidden
        if self._apps is not None:
            mine = await self._apps.for_bot(ctx.user_id, ctx.rules)
            ctx.apps, ctx.hidden = self._apps, ctx.hidden | mine.hidden
            if ctx.bot_scope is None:
                ctx.apps_to_open, ctx.apps_prompt = mine.connected, mine.not_connected
            else:
                ctx.apps_prompt = mine.prompt
        return ctx

    async def _build_system_prompt(
        self,
        user_id: str | None,
        user_message: str,
        user_cfg: UserSettings | None = None,
        channel: str | None = None,
        previous_user_message: str = "",
        conversation_summary: str = "",
        bot: Bot = MAIN,
        apps_prompt: str = "",
        vault_prompt: str = "",
    ) -> str:
        sections = [DEFAULT_SYSTEM_PROMPT]
        persona = bot_prompt(bot)
        if persona:
            sections.append(persona)
        memory = self._memory_for(bot)
        cfg = user_cfg if user_cfg is not None else await self._user_settings_for(user_id)
        active_channel = channel or cfg.preferred_channel or "web"
        sections.append(
            "User context:\n"
            f"- timezone: {cfg.timezone}\n"
            f"- now_local: {now_local_iso(cfg.timezone)}\n- coming days: {coming_days(cfg.timezone)}\n"
            f"- channel: {active_channel}"
        )
        if self._google is not None:
            sections.append(f"{google_prompt(self._files is not None and bool(user_id))} {NO_WAITING}")
        if apps_prompt:
            sections.append(apps_prompt)
        if vault_prompt:
            sections.append(vault_prompt)
        if self._web is not None:
            sections.append(WEB_PROMPT)
        if self._files is not None and user_id:
            sections.append(files_prompt(self._files))
        if self._reports is not None and user_id:
            sections.append(REPORTS_PROMPT)
        if self._browsers is not None and user_id and await self._browsers.enabled(user_id):
            sections.append(BROWSER_IN_CHAT)
        if self._skills is not None and user_id:
            skills = await self._skills.prompt(user_id, bot.scope)
            if skills:
                sections.append(skills)
        if self._bot_chat is not None and user_id:
            sections.append(await self._bot_chat.prompt(user_id, bot))
        if active_channel == "telegram":
            sections.append(
                "You are replying on Telegram. Keep answers short. Do not use wide tables."
            )
        if conversation_summary:
            sections.append(
                "Earlier in this conversation (summary):\n" + conversation_summary
            )

        if user_id and self._reminders is not None:
            due = await self._reminders.list_due(user_id)
            if due:
                lines = [
                    f"- {r.message} (due {format_datetime_local(r.due_at, cfg.timezone)})"
                    for r in due
                ]
                sections.append("Due reminders for this user:\n" + "\n".join(lines))

        if user_id and memory is not None:
            if hasattr(memory, "retrieve_for_prompt"):
                facts = await recall(memory, user_id, user_message, previous_user_message)
            else:
                facts = []
                seen: set[str] = set()
                for term in _memory_search_terms(user_message):
                    for fact in await memory.search(user_id, term, limit=5):
                        if fact.id not in seen:
                            seen.add(fact.id)
                            facts.append(fact)
                        if len(facts) >= 5:
                            break
                    if len(facts) >= 5:
                        break
            if facts:
                sections.append(render_memory_block(facts))
                accessed = _accessed_ids.get()
                if accessed is not None:
                    accessed.extend(fact.id for fact in facts)

        return "\n\n".join(filter(None, sections))

    def _source_label(self, tools_used: list[str], pending: PendingAction | None) -> str:
        if pending is not None:
            return f"policy:pending:{pending.tool_name}"
        if tools_used:
            return f"agent:{','.join(tools_used)}"
        return "llm"

    def _pending_action_payload(self, pending: PendingAction | None) -> dict | None:
        if pending is None:
            return None
        return {
            "action_id": pending.action_id,
            "tool_call_id": pending.tool_call_id,
            "tool_name": pending.tool_name,
            "arguments": pending.arguments,
            "reason": pending.reason,
            "words": ask_words(pending.tool_name),
            "editable": editable(pending.tool_name, pending.arguments),
        }

    async def _persist_llm_slice(
        self,
        user_id: str,
        conversation_id: str,
        messages: list[dict[str, Any]],
        start_index: int,
        files: list[dict[str, Any]] | None = None,
        reports: list[dict[str, Any]] | None = None,
    ) -> None:
        """files and reports = what was made on the way. The last answer keeps them."""
        if self._conversations is None:
            return
        new = messages[start_index:]
        last = next((m for m in reversed(new) if m.get("role") == "assistant"), None)
        for msg in new:
            role, content, metadata = llm_message_to_stored(msg)
            if files and msg is last:
                metadata["files"] = files
            if reports and msg is last:
                metadata["reports"] = reports
            if role not in ("user", "assistant", "tool"):
                continue
            await self._conversations.append_message(
                user_id, conversation_id, role, content, metadata
            )

    async def _capture_chat_memory(
        self,
        user_id: str | None,
        user_message: str,
        result: AgentResult,
        conversation_id: str | None = None,
        bot: Bot = MAIN,
    ) -> None:
        if not user_id or self._memory is None:
            return
        if result.pending_action is not None:
            return
        if "remember_fact" in (result.tools_used or []):
            return
        if (
            self._jobs is not None
            and self._conversations is not None
            and conversation_id
            and conversation_id != "conv-stub"
        ):
            await self._schedule_memory_extract(user_id, conversation_id)
            return
        facts = extract_chat_facts(user_message, result.message)
        if not facts:
            return
        await store_extracted_facts(self._memory_for(bot), user_id, facts, source="chat")

    async def _schedule_memory_extract(self, user_id: str, conversation_id: str) -> None:
        settings = await self._user_settings_for(user_id)
        if not learns_from_conversations(settings):
            return
        user_turns = 1
        last_message_id = conversation_id
        if hasattr(self._conversations, "count_user_messages"):
            user_turns = await self._conversations.count_user_messages(user_id, conversation_id)
        if hasattr(self._conversations, "latest_user_message_id"):
            latest = await self._conversations.latest_user_message_id(user_id, conversation_id)
            if latest:
                last_message_id = latest
        await enqueue_memory_extract(
            self._jobs,
            user_id,
            conversation_id,
            user_turns=user_turns,
            last_message_id=last_message_id,
            now=datetime.now(timezone.utc),
        )

    async def _finish_memory(
        self, user_id: str | None, conversation_id: str | None, llm: LLMProvider, bot: Bot = MAIN
    ) -> None:
        accessed = _accessed_ids.get() or []
        if user_id and self._memory is not None and accessed and hasattr(self._memory, "mark_accessed"):
            await self._memory.mark_accessed(user_id, accessed)
        if user_id and conversation_id and conversation_id != "conv-stub":
            await maybe_roll_summary(
                self._conversations, llm, self._memory_for(bot), user_id, conversation_id
            )

    async def _after_chat(
        self,
        user_id: str | None,
        message: str,
        result: AgentResult,
        conversation_id: str,
        llm: LLMProvider,
        bot: Bot = MAIN,
    ) -> None:
        who = {"user_id": user_id, "conversation_id": conversation_id, "bot_id": bot.scope}
        with usage_scope("memory_capture", **who):
            await self._capture_chat_memory(user_id, message, result, conversation_id, bot)
        with usage_scope("summary", **who):
            await self._finish_memory(user_id, conversation_id, llm, bot)

    async def _run_chat_agent(
        self,
        message: str,
        conversation_id: str | None,
        user_id: str | None,
        llm: LLMProvider,
        channel: str | None = None,
        bot: Bot = MAIN,
        file_ids: list[str] | None = None,
    ):
        with usage_scope("chat", user_id=user_id, conversation_id=conversation_id, bot_id=bot.scope):
            return await self._chat_turn(message, conversation_id, user_id, llm, channel, bot, file_ids or [])

    async def _chat_turn(
        self,
        message: str,
        conversation_id: str | None,
        user_id: str | None,
        llm: LLMProvider,
        channel: str | None,
        bot: Bot,
        file_ids: list[str],
    ):
        if file_ids and (self._files is None or not user_id):
            raise LookupError("Files aren’t set up on this server yet.")
        files = await self._files.pick(user_id, file_ids) if file_ids else []
        said = {"role": "user", "content": message, **({"files": [f.ref for f in files]} if files else {})}
        user_cfg = await self._user_settings_for(user_id)
        tool_ctx = await self._with_apps(self._tool_context(user_id, user_cfg.timezone, bot))
        tool_ctx.said = message
        if self._web is not None:
            self._web.allow(user_id, message)
        if not self._uses_persistence():
            conv_id = conversation_id or (f"{STUB_CONVERSATION}:{bot.scope}" if bot.scope else STUB_CONVERSATION)
            system_prompt = await self._build_system_prompt(
                user_id, message, user_cfg, channel=channel, bot=bot, apps_prompt=apps_prompt(tool_ctx, [{"role": "user", "content": message}]),
                vault_prompt=tool_ctx.vault_prompt,
            )
            tool_ctx.conversation_id = conv_id
            if files:
                await self._files.attach(user_id, files, conv_id, bot.scope)
            with await self._open_files(user_id, [said], llm):
                result = await run_agent(
                    llm,
                    self._tools,
                    message,
                    policy=self._policy,
                    user_id=user_id,
                    tool_ctx=tool_ctx,
                    system_prompt=system_prompt,
                    conversation_id=conv_id,
                    pending_store=self._pending_actions,
                    tool_logger=self._tool_logger,
                    files=said.get("files"),
                )
            result.files, result.reports = tool_ctx.made, tool_ctx.wrote
            log_agent_tools_summary(user_id, conv_id, result.tools_used)
            return conv_id, result

        if not user_id:
            raise ValueError("user_id required")

        if conversation_id:
            conv = await self._conversations.get_conversation(user_id, conversation_id)
            if conv is None:
                raise LookupError("conversation not found")
            conv_id = conversation_id
        else:
            conv_id = await self._conversations.create_conversation(
                user_id, **({"bot_id": bot.scope} if bot.scope else {})
            )
            bind_usage(conversation_id=conv_id)

        history = await self._conversations.list_messages(
            user_id, conv_id, limit=HISTORY_MESSAGE_LIMIT
        )
        if self._web is not None:
            self._web.allow(user_id, *(m.content for m in history if m.role == "user"))
        previous_user = ""
        for prior in reversed(history):
            if prior.role == "user" and prior.content:
                previous_user = prior.content
                break
        summary = ""
        if hasattr(self._conversations, "get_summary"):
            summary = await self._conversations.get_summary(user_id, conv_id) or ""
        if summary:
            history = history[-SUMMARY_VERBATIM:]
        system_prompt = await self._build_system_prompt(
            user_id,
            message,
            user_cfg,
            channel=channel,
            previous_user_message=previous_user,
            conversation_summary=summary,
            bot=bot,
            apps_prompt=apps_prompt(tool_ctx, [*stored_messages_to_llm(history, ""), {"role": "user", "content": message}]),
            vault_prompt=tool_ctx.vault_prompt,
        )
        llm_messages = stored_messages_to_llm(history, system_prompt)
        await self._conversations.append_message(
            user_id, conv_id, "user", message, {"files": said["files"]} if files else None
        )
        if files:
            await self._files.attach(user_id, files, conv_id, bot.scope)
        llm_messages.append(said)
        ctx = tool_ctx
        ctx.conversation_id = conv_id
        # The shortcuts only read the words, so a message with files goes to the model.
        shortcut = None if files else await _try_calculator_shortcut(
            message, self._tools, ctx, self._tool_logger
        )
        if shortcut is not None:
            await self._conversations.append_message(
                user_id, conv_id, "assistant", shortcut.message
            )
            log_agent_tools_summary(user_id, conv_id, shortcut.tools_used)
            return conv_id, shortcut

        pending = None if files else await _try_confirm_tool_shortcut(
            message,
            llm_messages,
            self._tools,
            ctx,
            self._pending_actions,
            conv_id,
        )
        if pending is not None:
            meta: dict[str, Any] = {}
            if pending.pending_action is not None:
                pa = pending.pending_action
                meta["tool_calls"] = tool_calls_metadata_for_pending(
                    pa.tool_call_id, pa.tool_name, pa.arguments
                )
            await self._conversations.append_message(
                user_id, conv_id, "assistant", pending.message, meta or None
            )
            log_agent_tools_summary(user_id, conv_id, pending.tools_used)
            return conv_id, pending

        agent_start = len(llm_messages)

        with await self._open_files(user_id, llm_messages, llm):
            result = await run_agent_with_messages(
                llm,
                self._tools,
                llm_messages,
                policy=self._policy,
                user_id=user_id,
                tool_ctx=tool_ctx,
                conversation_id=conv_id,
                pending_store=self._pending_actions,
                tool_logger=self._tool_logger,
            )
        if result.pending_action is not None:
            apply_pending_confirm_to_messages(llm_messages, result.message)
        result.files, result.reports = tool_ctx.made, tool_ctx.wrote
        await self._persist_llm_slice(user_id, conv_id, llm_messages, agent_start, result.files, result.reports)
        log_agent_tools_summary(user_id, conv_id, result.tools_used)
        return conv_id, result

    def _chat_error_response(self, exc: Exception, llm: LLMProvider | None) -> dict:
        if isinstance(exc, PlanLimitError):
            return {"error": str(exc), "status_code": 402}
        if isinstance(exc, BotUnavailable):
            return {"error": str(exc), "status_code": 409}
        if isinstance(exc, ValueError):
            return {"error": str(exc), "status_code": 401}
        if isinstance(exc, LookupError):
            return {"error": str(exc), "status_code": 404}
        llm_err = self._llm_provider_error(exc, llm)
        if llm_err is not None:
            return llm_err
        raise exc

    @staticmethod
    def _llm_provider_error(exc: Exception, llm: LLMProvider | None) -> dict | None:
        """Map vendor SDK errors to a client-safe chat error payload."""
        explained = explain_model_error(exc, llm)
        if explained is not None:
            return {"error": explained, "status_code": 400}
        if is_busy(exc):
            return {"error": BUSY, "status_code": 503}

        try:
            from anthropic import APIError as AnthropicAPIError
        except ImportError:
            AnthropicAPIError = ()  # type: ignore[misc, assignment]

        try:
            from openai import APIError as OpenAIAPIError
        except ImportError:
            OpenAIAPIError = ()  # type: ignore[misc, assignment]

        if isinstance(exc, (OpenAIAPIError, AnthropicAPIError)):
            status = getattr(exc, "status_code", None)
            # 401 tells our client to sign in again. 400 (the user's own key) and 402 (their plan)
            # carry words written for them, so the server's own key must not use any of these.
            if not isinstance(status, int) or status in (400, 401, 402, 403) or status < 400 or status > 599:
                status = 502
            return {"error": str(exc), "status_code": status}
        return None

    async def chat(
        self,
        message: str,
        conversation_id: str | None = None,
        user_id: str | None = None,
        channel: str | None = None,
        bot_id: str | None = None,
        file_ids: list[str] | None = None,
    ) -> dict:
        token = _accessed_ids.set([])
        try:
            llm: LLMProvider | None = None
            ticket = None
            try:
                bot = await self._bot_for(user_id, conversation_id, bot_id)
                ticket = await self._take_message(user_id)
                llm = await self._llm_for(user_id)
                conv_id, result = await self._run_chat_agent(
                    message, conversation_id, user_id, llm, channel=channel, bot=bot, file_ids=file_ids
                )
            except Exception as exc:
                await self._give_back(ticket)
                return self._chat_error_response(exc, llm)

            await self._after_chat(user_id, message, result, conv_id, llm, bot)
        finally:
            _accessed_ids.reset(token)

        return {
            "message": result.message,
            "conversation_id": conv_id,
            "provider": llm.name,
            "model": llm.model,
            "source": self._source_label(result.tools_used, result.pending_action),
            "tools_used": result.tools_used or None,
            "pending_action": self._pending_action_payload(result.pending_action),
            "files": result.files,
            "reports": result.reports,
        }

    async def stream_chat(
        self,
        message: str,
        conversation_id: str | None = None,
        user_id: str | None = None,
        channel: str | None = None,
        bot_id: str | None = None,
        file_ids: list[str] | None = None,
    ) -> AsyncIterator[str]:
        yield json.dumps({"type": "status", "phase": "thinking"})

        token = _accessed_ids.set([])
        try:
            llm: LLMProvider | None = None
            ticket = None
            try:
                bot = await self._bot_for(user_id, conversation_id, bot_id)
                ticket = await self._take_message(user_id)
                llm = await self._llm_for(user_id)
                conv_id, result = await self._run_chat_agent(
                    message, conversation_id, user_id, llm, channel=channel, bot=bot, file_ids=file_ids
                )
            except Exception as exc:
                await self._give_back(ticket)
                err = self._chat_error_response(exc, llm)
                yield json.dumps({"type": "error", "error": err["error"], "status_code": err["status_code"]})
                return

            await self._after_chat(user_id, message, result, conv_id, llm, bot)
        finally:
            _accessed_ids.reset(token)

        if result.pending_action is not None:
            yield json.dumps(
                {
                    "type": "confirm_required",
                    "conversation_id": conv_id,
                    "pending_action": self._pending_action_payload(result.pending_action),
                }
            )

        for chunk in re.findall(r"\S+\s*|\n", result.message):
            yield json.dumps({"type": "token", "content": chunk})

        yield json.dumps(
            {
                "type": "done",
                "conversation_id": conv_id,
                "provider": llm.name,
                "model": llm.model,
                "source": self._source_label(result.tools_used, result.pending_action),
                "tools_used": result.tools_used or None,
                "pending_action": self._pending_action_payload(result.pending_action),
                "files": result.files,
                "reports": result.reports,
            }
        )

    async def approve_action(
        self, action_id: str, user_id: str | None, *, always: bool = False, edits: dict[str, str] | None = None
    ) -> dict:
        """always = and stop asking this bot's user about this kind of action. edits = texts the user rewrote."""
        if not user_id:
            return {"error": "user_id required", "status_code": 401}
        if self._pending_actions is None:
            return {"error": "pending actions not configured", "status_code": 503}

        record = await self._pending_actions.get_for_user(action_id, user_id)
        if record is None:
            return {"error": "action not found", "status_code": 404}
        if record.status != "pending":
            return {"error": f"action already {record.status}", "status_code": 409}
        if _action_expired(record.created_at):
            await self._pending_actions.set_status(action_id, user_id, "expired")
            return {"error": "action expired", "status_code": 409}
        if always and (problem := always_problem(record.tool_name)):
            return {"error": problem, "status_code": 409}
        try:
            record, note = with_edits(record, edits)
        except EditError as exc:
            return {"error": str(exc), "status_code": 422}

        try:
            bot = await self._bot_for(user_id, record.conversation_id)
        except (BotUnavailable, LookupError) as exc:
            return self._chat_error_response(exc, None)

        claimed = await self._pending_actions.set_status(action_id, user_id, "executing")
        if not claimed:
            return {"error": "action already resolved", "status_code": 409}

        approved_call = ToolCall(
            id=record.tool_call_id,
            name=record.tool_name,
            arguments=record.arguments,
        )
        messages = list(record.messages)
        resume_start = len(messages)
        user_cfg = await self._user_settings_for(user_id)
        try:
            llm = await self._llm_for(user_id)
            if always and self._bots is not None:
                await self._bots.always_allow(user_id, bot.scope, record.tool_name)
                bot = await self._bots.resolve(user_id, bot.scope)
            tool_ctx = await self._with_apps(self._tool_context(user_id, user_cfg.timezone, bot))
            tool_ctx.conversation_id = record.conversation_id
            with usage_scope(
                "approval", user_id=user_id, conversation_id=record.conversation_id, bot_id=bot.scope
            ), await self._open_files(user_id, messages, llm):
                result = await resume_agent_after_approval(
                    llm,
                    self._tools,
                    messages,
                    approved_call,
                    tool_ctx,
                    policy=self._policy,
                    pending_store=self._pending_actions,
                    conversation_id=record.conversation_id,
                    tool_logger=self._tool_logger,
                    note=note,
                )
        except Exception as exc:
            await self._pending_actions.set_status(
                action_id, user_id, "pending", only_if="executing"
            )
            if isinstance(exc, ModelKeyError):
                return {"error": str(exc), "status_code": 400}
            raise
        await self._pending_actions.set_status(
            action_id, user_id, "executed", only_if="executing"
        )

        if result.pending_action is not None:
            apply_pending_confirm_to_messages(messages, result.message)
        conv_id = record.conversation_id or "conv-stub"
        if self._conversations is not None and record.conversation_id:
            await self._persist_llm_slice(user_id, record.conversation_id, messages, resume_start, tool_ctx.made, tool_ctx.wrote)

        return {
            "message": result.message,
            "conversation_id": conv_id,
            "provider": llm.name,
            "model": llm.model,
            "source": self._source_label(result.tools_used, result.pending_action),
            "tools_used": result.tools_used or None,
            "pending_action": self._pending_action_payload(result.pending_action),
            "action_id": action_id,
            "bot_id": tool_ctx.bot_id,
            "files": tool_ctx.made,
            "reports": tool_ctx.wrote,
            "status": "executed",
        }

    async def reject_action(self, action_id: str, user_id: str | None) -> dict:
        if not user_id:
            return {"error": "user_id required", "status_code": 401}
        if self._pending_actions is None:
            return {"error": "pending actions not configured", "status_code": 503}

        record = await self._pending_actions.get_for_user(action_id, user_id)
        if record is None:
            return {"error": "action not found", "status_code": 404}
        if record.status != "pending":
            return {"error": f"action already {record.status}", "status_code": 409}
        if _action_expired(record.created_at):
            await self._pending_actions.set_status(action_id, user_id, "expired")
            return {"error": "action expired", "status_code": 409}

        rejected = await self._pending_actions.set_status(action_id, user_id, "rejected")
        if not rejected:
            return {"error": "action already resolved", "status_code": 409}
        return {
            "action_id": action_id,
            "status": "rejected",
            "message": f"Cancelled `{app_title(record.tool_name) or record.tool_name}`.",
        }

    async def list_conversations_for_user(
        self, user_id: str, limit: int = 20, bot_id: str | None = None
    ) -> list[dict]:
        if self._conversations is None:
            return []
        convs = await self._conversations.list_conversations(user_id, limit=limit, bot_id=bot_id)
        return [
            {
                "id": c.id,
                "title": c.title,
                "created_at": c.created_at.isoformat(),
                "updated_at": c.updated_at.isoformat(),
            }
            for c in convs
        ]

    async def list_messages_for_user(
        self, user_id: str, conversation_id: str, limit: int = 100
    ) -> list[dict] | None:
        if self._conversations is None:
            return None
        conv = await self._conversations.get_conversation(user_id, conversation_id)
        if conv is None:
            return None
        rows = await self._conversations.list_messages(user_id, conversation_id, limit=limit)
        out = [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "metadata": m.metadata,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ]
        if out:
            out[-1]["metadata"] = await self._as_asked(user_id, out[-1])
        return out

    async def _as_asked(self, user_id: str, message: dict) -> dict:
        """A question still open shows what a yes will do: the exact files, not the names the model wrote."""
        metadata = message["metadata"] or {}
        calls = metadata.get("tool_calls")
        found = _ACTION_ID.search(message["content"] or "") if calls else None
        if found is None or self._pending_actions is None:
            return metadata
        record = await self._pending_actions.get_for_user(found[1], user_id)
        if record is None or record.tool_call_id != calls[0].get("id"):
            return metadata
        return {**metadata, "tool_calls": tool_calls_metadata_for_pending(record.tool_call_id, record.tool_name, record.arguments),
                **({"reason": record.reason} if record.reason else {})}
