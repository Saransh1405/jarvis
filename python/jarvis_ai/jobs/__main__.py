"""Durable job worker. Run as `python -m jarvis_ai.jobs`."""

import asyncio
import logging
from datetime import datetime, timezone

from jarvis_ai.actions.repository import PendingActionsRepository
from jarvis_ai.billing import build_billing
from jarvis_ai.bots import build_bots
from jarvis_ai.browser import build_browsers
from jarvis_ai.config.settings import Settings
from jarvis_ai.db import create_pool, run_migrations
from jarvis_ai.delivery import build_delivery_stack
from jarvis_ai.files import build_files, build_recordings
from jarvis_ai.images import build_images
from jarvis_ai.videos import VIDEO_JOB_KIND, build_videos
from jarvis_ai.reports import build_reports
from jarvis_ai.findings import findings_store
from jarvis_ai.apps import build_apps, build_own_apps
from jarvis_ai.google import build_drive, build_google
from jarvis_ai.conversations.repository import ConversationsRepository
from jarvis_ai.jobs.memory_extract import (
    MemoryEmbedHandler,
    MemoryExtractHandler,
    enqueue_unembedded,
)
from jarvis_ai.jobs.reminder_fire import ReminderFireHandler
from jarvis_ai.jobs.worker import TaskLane, ping_handler, run_once
from jarvis_ai.memory.embeddings import build_embedder
from jarvis_ai.memory.store import PostgresMemoryStore
from jarvis_ai.model_keys import build_model_keys
from jarvis_ai.observability.usage_meter import PostgresUsageMeter
from jarvis_ai.notes.repository import NotesRepository
from jarvis_ai.observability.tool_log import ToolCallLogger
from jarvis_ai.reminders.repository import RemindersRepository
from jarvis_ai.skills import Skills, skills_store
from jarvis_ai.suggestions import suggestions_store
from jarvis_ai.suggestions.check_ins import CHECK_IN_KIND, CheckIns
from jarvis_ai.tasks import TASK_JOB_KIND, JobDispatcher, ReplyWatcher, TaskRunHandler, TaskService, build_task_runner, step_llm_for
from jarvis_ai.tasks.repository import TasksRepository
from jarvis_ai.triggers.watcher import TriggerWatcher
from jarvis_ai.user_settings.repository import UserSettingsRepository
from jarvis_ai.vault import build_vault
from jarvis_ai.web import build_web

logger = logging.getLogger(__name__)


async def _loop() -> None:
    settings = Settings()
    if not settings.database_url:
        logger.error("DATABASE_URL is required for the job worker; waiting")
        while True:
            await asyncio.sleep(60)

    pool = await create_pool(settings.database_url)
    await run_migrations(pool)
    reminders = RemindersRepository(pool)
    user_settings = UserSettingsRepository(pool)
    pending = PendingActionsRepository(pool)
    meter = PostgresUsageMeter(pool)
    google = build_google(settings, pool)
    drive = build_drive(settings, pool)
    apps = build_apps(settings, pool)
    own = build_own_apps(settings, pool)
    model_keys = build_model_keys(settings, pool, meter)
    web = build_web(settings)
    billing = build_billing(settings, pool, model_keys)
    browsers = build_browsers(settings, pool, billing)
    vault = build_vault(settings, pool, browsers)
    embedder = build_embedder(settings, meter)
    files = build_files(settings, pool, billing, embedder)
    build_images(settings, billing, meter, files)
    build_recordings(settings, billing, meter, files)
    reports = build_reports(settings, pool)
    stack = build_delivery_stack(
        pool, settings, user_settings, reminders, pending, meter, google, model_keys, files
    )
    videos = build_videos(settings, billing, meter, files, stack.notifier)
    memory = PostgresMemoryStore(pool, embedder=embedder)
    conversations = ConversationsRepository(pool)
    bots = build_bots(settings, pool)
    skills = Skills(
        skills_store(pool), bots=bots, billing=billing, user_settings=user_settings, notifier=stack.notifier,
        google=google, web=web, apps=apps, files=files, reports=reports,
    )
    reports.skills = skills
    if files is not None:
        files.skills = skills
    task_handlers = _task_handlers(
        settings, stack, pool, meter, reminders, pending, user_settings, memory, google, model_keys, web, billing,
        bots, skills, browsers, apps, files, reports, vault, drive, own,
    )
    if videos is not None:
        task_handlers[VIDEO_JOB_KIND] = videos.handle
    watcher = ReplyWatcher(
        TasksRepository(pool),
        google=google,
        pending_actions=pending,
        dispatch=JobDispatcher(stack.jobs),
        notifier=stack.notifier,
    )
    triggers = TriggerWatcher(skills_store(pool), skills=skills, bots=bots, sources=skills.sources)
    planner = stack.briefs._llm
    check_ins = CheckIns(
        suggestions_store(pool), settings_store=user_settings, notifier=stack.notifier, jobs=stack.jobs, tasks=TasksRepository(pool),
        skills=skills, bots=bots, google=google, llm=step_llm_for(settings, planner, meter) if planner is not None else None, model_keys=model_keys,
    )
    # Tasks and videos can take minutes, so they run beside the quick jobs instead of holding up reminders.
    lane = TaskLane(
        stack.jobs,
        task_handlers,
        kinds=(TASK_JOB_KIND, VIDEO_JOB_KIND),
        lease_seconds=settings.job_lease_seconds,
        slots=settings.worker_task_slots,
    )
    handlers = {
        "ping": ping_handler,
        "reminder_fire": ReminderFireHandler(reminders, stack.notifier, stack.jobs),
        "daily_brief": stack.briefs.handle,
        CHECK_IN_KIND: check_ins.handle,
        "memory_embed": MemoryEmbedHandler(memory, embedder),
        "memory_extract": MemoryExtractHandler(
            memory,
            conversations,
            user_settings,
            stack.briefs._llm,
            stack.notifier,
            model_keys,
        ),
    }
    logger.info(
        "job worker started poll=%ss batch=%s",
        settings.worker_poll_interval_seconds,
        settings.worker_batch_size,
    )
    try:
        while True:
            try:
                await stack.jobs.heartbeat()
                await stack.briefs.ensure_scheduled(datetime.now(timezone.utc))
                await check_ins.ensure_scheduled()
                await enqueue_unembedded(memory, stack.jobs)
                if skills.tasks is not None:
                    await skills.fire_due()
                    triggers.poke()
                if files is not None:
                    await files.sweep()
                    await files.embed_parts()
                await lane.fill()
                watcher.poke()
                claimed = await run_once(
                    stack.jobs,
                    handlers,
                    lease_seconds=settings.job_lease_seconds,
                    batch_size=settings.worker_batch_size,
                    skip=(TASK_JOB_KIND, VIDEO_JOB_KIND),
                )
                if claimed:
                    logger.info("claimed %s job(s)", claimed)
            except Exception:
                logger.exception("job worker iteration failed")
            await asyncio.sleep(settings.worker_poll_interval_seconds)
    finally:
        await lane.stop()
        await watcher.stop()
        await triggers.stop()
        if browsers is not None:
            await browsers.aclose()
        if stack.telegram_client is not None:
            await stack.telegram_client.aclose()
        if google is not None:
            await google.aclose()
        if drive is not None:
            await drive.aclose()
        if apps is not None:
            await apps.aclose()
        if own is not None:
            await own.aclose()
        if web is not None:
            await web.aclose()
        if files is not None:
            await files.aclose()
        await billing.aclose()
        await pool.close()


def _task_handlers(
    settings, stack, pool, meter, reminders, pending, user_settings, memory, google, model_keys, web, billing,
    bots, skills, browsers, apps, files, reports, vault, drive=None, own=None,
) -> dict:
    planner = stack.briefs._llm
    if planner is None:
        logger.warning("no LLM configured; task_run jobs will fail")
        return {}
    tasks = TasksRepository(pool)
    runner = build_task_runner(
        settings,
        planner,
        meter,
        tasks=tasks,
        pending_actions=pending,
        tool_logger=ToolCallLogger(pool),
        user_settings=user_settings,
        notes=NotesRepository(pool),
        reminders=reminders,
        memory=memory,
        jobs=stack.jobs,
        google=google,
        drive=drive,
        model_keys=model_keys,
        web=web,
        billing=billing,
        bots=bots,
        skills=skills,
        findings=findings_store(pool),
        browsers=browsers,
        vault=vault,
        apps=apps,
        files=files,
        reports=reports,
        own=own,
    )
    skills.tasks = TaskService(tasks, runner, pending, JobDispatcher(stack.jobs), billing, bots)
    return {TASK_JOB_KIND: TaskRunHandler(runner)}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines include full URLs
    asyncio.run(_loop())


if __name__ == "__main__":
    main()
