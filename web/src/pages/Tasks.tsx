import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Chip, PreviewNote } from "../components/ui";
import { num } from "../lib/format";
import { usePreview, usedTokens, type TaskStatus } from "../lib/preview";

const TABS: [TaskStatus | "all", string][] = [
  ["all", "All"],
  ["wait", "Needs you"],
  ["run", "Working"],
  ["done", "Done"],
  ["fail", "Stopped"],
];
export const STATUS_LABEL: Record<TaskStatus, string> = { wait: "Needs you", run: "Working", done: "Done", fail: "Stopped" };

export default function Tasks() {
  const { tasks, addTask } = usePreview();
  const [tab, setTab] = useState<TaskStatus | "all">("all");
  const [draft, setDraft] = useState("");
  const navigate = useNavigate();
  const shown = tab === "all" ? tasks : tasks.filter((t) => t.status === tab);

  function start(e: FormEvent) {
    e.preventDefault();
    if (draft.trim()) navigate(`/tasks/${addTask(draft.trim())}`);
  }

  return (
    <main className="page">
      <h1>Tasks</h1>
      <p className="lead">Jobs I work on in the background. I stop and ask before anything risky.</p>
      <PreviewNote what="Background tasks" />
      <form onSubmit={start} className="card" style={{ marginTop: 24, padding: 12, display: "flex", gap: 10, borderRadius: 32 }}>
        <input className="field" style={{ border: 0, fontSize: 19 }} aria-label="New task" placeholder="Find three dentists near me open on Saturday…" value={draft} onChange={(e) => setDraft(e.target.value)} />
        <button className="btn go" type="submit">Start task</button>
      </form>
      <div className="seg mt" role="group" aria-label="Filter tasks">
        {TABS.map(([k, label]) => (
          <button key={k} aria-pressed={tab === k} onClick={() => setTab(k)}>
            {label} ({k === "all" ? tasks.length : tasks.filter((t) => t.status === k).length})
          </button>
        ))}
      </div>
      <div className="stack" style={{ marginTop: 20 }}>
        {shown.length === 0 && <p className="muted">Nothing here.</p>}
        {shown.map((t) => (
          <Link key={t.id} to={`/tasks/${t.id}`} className="card" style={{ color: "inherit", textDecoration: "none", display: "flex", flexWrap: "wrap", gap: "10px 24px", alignItems: "center", padding: 22 }}>
            <div style={{ flex: "1 1 280px", minWidth: 0 }}>
              <h3>{t.title}</h3>
              <span className="muted small">
                {t.when} · step {Math.min(t.at + (t.status === "done" ? 0 : 1), t.steps.length)} of {t.steps.length} · {num(usedTokens(t))} tokens
              </span>
            </div>
            <Chip tone={t.status}>{STATUS_LABEL[t.status]}</Chip>
          </Link>
        ))}
      </div>
    </main>
  );
}
