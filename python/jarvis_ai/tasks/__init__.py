"""Background tasks: plan once, run steps cheaply, stop for approvals."""

from jarvis_ai.config.settings import Settings
from jarvis_ai.llm.base import LLMProvider
from jarvis_ai.llm.factory import create_llm_provider
from jarvis_ai.tasks.memory import InMemoryTasksStore
from jarvis_ai.tasks.models import Task, TaskStep
from jarvis_ai.tasks.runner import TaskRunner
from jarvis_ai.tasks.service import (
    TASK_JOB_KIND,
    InlineDispatcher,
    JobDispatcher,
    TaskConflict,
    TaskRunHandler,
    TaskService,
)
from jarvis_ai.tasks.watch import ReplyWatcher
from jarvis_ai.tools.registry import build_default_registry


def step_llm_for(settings: Settings, planner: LLMProvider, meter=None) -> LLMProvider:
    """The small model for task steps, or the planner's model when none is set."""
    small = settings.llm_small_model.strip()
    if not small or small == planner.model:
        return planner
    return create_llm_provider(settings, meter, model=small)


def build_task_runner(settings: Settings, planner: LLMProvider, meter=None, **stores) -> TaskRunner:
    return TaskRunner(
        stores.pop("tasks"),
        planner_llm=planner,
        step_llm=step_llm_for(settings, planner, meter),
        registry=stores.pop("registry", None)
        or build_default_registry(
            google=stores.get("google") is not None,
            google_agent=getattr(stores.get("google"), "agent", False),
            google_files=stores.get("drive") is not None,
            web=stores.get("web") is not None,
            browser=stores.get("browsers") is not None,
            tasks=True,
            files=stores.get("files") is not None,
            images=stores.get("files") is not None and stores["files"].images is not None,
            videos=stores.get("files") is not None and stores["files"].videos is not None,
            reports=stores.get("reports") is not None,
            vault=stores.get("vault") is not None,
            team=stores.get("bots") is not None,
            own=stores.get("own") is not None,
            apps=stores["apps"].apps if stores.get("apps") is not None else (),
        ),
        usd_inr=settings.usd_inr,
        **stores,
    )


__all__ = [
    "TASK_JOB_KIND",
    "InMemoryTasksStore",
    "InlineDispatcher",
    "JobDispatcher",
    "ReplyWatcher",
    "Task",
    "TaskConflict",
    "TaskRunHandler",
    "TaskRunner",
    "TaskService",
    "TaskStep",
    "build_task_runner",
    "step_llm_for",
]
