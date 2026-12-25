import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Chip, ErrorNote, Loading } from "../components/ui";
import { createTask, fetchBots, fetchTasks, isTaskWorking, taskTone, type TaskItem, type TaskTone } from "../lib/api";
import { num, when } from "../lib/format";
import { useLoad } from "../lib/hooks";

const TABS: [TaskTone | "all", string][] = [
  ["all", "All"],
  ["wait", "Needs you"],
  ["run", "Working"],
  ["sleep", "Waiting for a reply"],
  ["done", "Done"],
  ["fail", "Stopped"],
];
export const STATUS_LABEL: Record<TaskTone, string> = { wait: "Needs you", run: "Working", sleep: "Waiting for a reply", done: "Done", fail: "Stopped" };

export const statusLabel = (t: TaskItem): string => (t.status === "cancelled" ? "Cancelled" : STATUS_LABEL[taskTone(t.status)]);

/** Steps the user sees: the planning step is bookkeeping, not part of the work. */
export const workSteps = (t: TaskItem) => t.steps.filter((s) => s.model_tier !== "big");

function progress(t: TaskItem): string {
  const steps = workSteps(t);
  if (t.goal) return `${steps.length} action${steps.length === 1 ? "" : "s"}`;
  if (!steps.length) return t.status === "queued" ? "Starting" : "Planning";
  const finished = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const at = t.status === "done" ? finished : Math.min(finished + 1, steps.length);
  return `step ${at} of ${steps.length}`;
}

export default function Tasks() {
  const [tab, setTab] = useState<TaskTone | "all">("all");
  const [draft, setDraft] = useState("");
  const [params] = useSearchParams();
  const [botId, setBotId] = useState(params.get("bot") ?? "");
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState("");
  const navigate = useNavigate();
  const { data, error, loading, reload } = useLoad(() => fetchTasks());
  const { data: bots } = useLoad(() => fetchBots().catch(() => [])); // only for names; tasks work without them
  const botName = (id: string) => bots?.find((b) => b.id === id)?.name;
  const tasks = data ?? [];
  const shown = tab === "all" ? tasks : tasks.filter((t) => taskTone(t.status) === tab);
  const working = tasks.some((t) => isTaskWorking(t.status));

  const asleep = tasks.some((t) => t.status === "watching");

  // Keep the list fresh while something is running, and now and then while a reply may come.
  useEffect(() => {
    if (!working && !asleep) return;
    const timer = setInterval(() => void reload(), working ? 3000 : 30000);
    return () => clearInterval(timer);
  }, [working, asleep, reload]);

  async function start(e: FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text || starting) return;
    setStarting(true);
    setStartError("");
    try {
      const task = await createTask(text, botId);
      navigate(`/tasks/${task.id}`);
    } catch (err) {
      setStartError(err instanceof Error ? err.message : "Couldn’t start that task.");
      setStarting(false);
    }
  }

  return (
    <main className="page">
      <h1>Tasks</h1>
      <p className="lead">Jobs I work on in the background. I stop and ask before anything risky.</p>
      <form onSubmit={start} className="card" style={{ marginTop: 24, padding: 12, display: "flex", flexWrap: "wrap", gap: 10, borderRadius: 32 }}>
        <input className="field" style={{ border: 0, fontSize: 19, flex: "1 1 260px", width: "auto" }} aria-label="New task" placeholder="Sum up my notes from this week…" value={draft} onChange={(e) => setDraft(e.target.value)} />
        {bots && bots.length > 1 && (
          <select className="field" style={{ flex: "0 1 180px", width: "auto" }} aria-label="Which bot does it" value={botId || bots[0]!.id} onChange={(e) => setBotId(e.target.value)}>
            {bots.map((b) => <option key={b.id} value={b.id} disabled={b.paused}>{b.name}{b.paused ? " (paused)" : ""}</option>)}
          </select>
        )}
        <button className="btn go" type="submit" disabled={starting || !draft.trim()}>
          {starting ? "Starting…" : "Start task"}
        </button>
      </form>
      <ErrorNote text={startError} />
      <div className="seg mt" role="group" aria-label="Filter tasks">
        {TABS.map(([k, label]) => (
          <button key={k} aria-pressed={tab === k} onClick={() => setTab(k)}>
            {label} ({k === "all" ? tasks.length : tasks.filter((t) => taskTone(t.status) === k).length})
          </button>
        ))}
      </div>
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />
      {data && (
        <div className="stack" style={{ marginTop: 20 }}>
          {shown.length === 0 && <p className="muted">{tasks.length ? "Nothing here." : "No tasks yet. Start one above."}</p>}
          {shown.map((t) => (
            <Link key={t.id} to={`/tasks/${t.id}`} className="card" style={{ color: "inherit", textDecoration: "none", display: "flex", flexWrap: "wrap", gap: "10px 24px", alignItems: "center", padding: 22 }}>
              <div style={{ flex: "1 1 280px", minWidth: 0 }}>
                <h3>{t.title}</h3>
                <span className="muted small">
                  {t.bot_id && botName(t.bot_id) ? `${botName(t.bot_id)} · ` : ""}{when(t.created_at)} · {progress(t)} · {num(t.tokens)} tokens
                </span>
              </div>
              <Chip tone={taskTone(t.status)}>{statusLabel(t)}</Chip>
            </Link>
          ))}
        </div>
      )}
    </main>
  );
}
