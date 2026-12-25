import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import TaskAsk from "../components/TaskAsk";
import { Bar, Chip, ErrorNote, Linked, Loading, Toast } from "../components/ui";
import {
  cancelTask,
  createSkill,
  fetchTask,
  isTaskWorking,
  retryTask,
  taskTone,
  UnauthorizedError,
  watchTask,
  type ModelTier,
  type TaskStepItem,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { inr, num, RATE, when } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";
import { statusLabel, workSteps } from "./Tasks";

const TIER_LABEL: Record<ModelTier, string> = { big: "Bigger model", small: "Smaller model", none: "No AI" };

function stepState(s: TaskStepItem, asleep: boolean): { cls: string; label: string } {
  switch (s.status) {
    case "done":
      return { cls: "ok", label: TIER_LABEL[s.model_tier] };
    case "running":
      return { cls: "now", label: "Working" };
    case "waiting":
      return { cls: "now", label: asleep ? "Waiting for a reply" : "Waiting for you" };
    case "failed":
      return { cls: "bad", label: "Stopped here" };
    case "skipped":
      return { cls: "", label: "Skipped" };
    default:
      return { cls: "", label: "" };
  }
}

export default function TaskDetail() {
  const { id = "" } = useParams();
  const { signOut } = useAuth();
  const { data: t, setData, error, loading, reload } = useLoad(() => fetchTask(id), [id]);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [saved, setSaved] = useState(false);
  const { toast, show } = useToast();
  const working = t ? isTaskWorking(t.status) : false;

  // Follow the task live while it is working. The stream ends when it finishes or waits.
  useEffect(() => {
    if (!working) return;
    const ctrl = new AbortController();
    let retry: ReturnType<typeof setTimeout> | undefined;
    watchTask(id, (task) => setData(task), ctrl.signal).catch((e) => {
      if (ctrl.signal.aborted) return;
      if (e instanceof UnauthorizedError) signOut();
      else retry = setTimeout(() => void reload(), 3000);
    });
    return () => {
      ctrl.abort();
      if (retry) clearTimeout(retry);
    };
  }, [id, working, setData, reload, signOut]);

  // A reply can come at any time, so look again now and then.
  const asleep = t?.status === "watching";
  useEffect(() => {
    if (!asleep) return;
    const timer = setInterval(() => void reload(), 20000);
    return () => clearInterval(timer);
  }, [asleep, reload]);

  async function act(run: () => Promise<unknown>, done?: string) {
    setBusy(true);
    setActionError("");
    try {
      await run();
      if (done) show(done);
      await reload();
    } catch (e) {
      if (e instanceof UnauthorizedError) signOut();
      else setActionError(e instanceof Error ? e.message : "That didn’t work.");
    } finally {
      setBusy(false);
    }
  }

  if (loading && !t) return <main className="page"><Loading /></main>;
  if (!t) {
    return (
      <main className="page">
        <ErrorNote text={error || "That task doesn’t exist any more."} />
        <Link to="/tasks" className="btn quiet" style={{ marginTop: 16 }}>All tasks</Link>
      </main>
    );
  }

  const steps = workSteps(t);
  const top = Math.max(1, ...t.steps.map((s) => s.tokens));
  const ask = t.status === "waiting" ? t.pending_action : null;

  return (
    <main className="page" style={{ maxWidth: 1120, margin: "0 auto" }}>
      <Link to="/tasks" className="btn quiet" style={{ marginBottom: 22 }}>All tasks</Link>
      <div className="between">
        <h1 style={{ fontSize: "clamp(34px, 4.4vw, 54px)", maxWidth: 820 }}>{t.title}</h1>
        <Chip tone={taskTone(t.status)}>{statusLabel(t)}</Chip>
      </div>
      <p className="muted" style={{ marginTop: 10 }}>
        {when(t.created_at)}
        {t.skill_id ? <> · from a <Link to="/skills">{t.source === "routine" ? "routine" : "skill"}</Link></> : t.title !== t.request && <> · “{t.request}”</>}
      </p>
      <ErrorNote text={actionError} />

      <div className="row mt">
        <div style={{ flex: "1.5 1 480px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
          {ask && <TaskAsk ask={ask} busy={busy} act={act} />}
          {t.watching && (
            <section className="card page" style={{ background: "#e9eef8", boxShadow: "none" }}>
              <h2>Waiting for a reply</h2>
              <p style={{ marginTop: 6, overflowWrap: "anywhere" }}>
                I’m watching your Gmail for an answer from {t.watching.senders.join(" or ")}. I’ll tell you when it comes. If nothing comes by {when(t.watching.until)}, I’ll stop and let you know.
              </p>
            </section>
          )}
          {t.goal && (working || t.status === "waiting") && (
            <section className="card page" style={{ background: "#e9eef8", boxShadow: "none" }}>
              <h2>I’m finished when I have</h2>
              <ul style={{ margin: "8px 0 14px", paddingLeft: 20 }}>
                {t.goal.done_when.map((d) => <li key={d} style={{ marginBottom: 4, overflowWrap: "anywhere" }}>{d}</li>)}
              </ul>
              <div className="between small" style={{ marginBottom: 6 }}>
                <span>Spent so far</span>
                <span>₹{((t.cost_usd ?? 0) * RATE).toFixed(2)} of ₹{num(t.goal.limit_inr)}</span>
              </div>
              <Bar value={(t.cost_usd ?? 0) * RATE} max={t.goal.limit_inr} />
            </section>
          )}
          {t.status === "failed" && (
            <section className="card" style={{ background: "#141d38", color: "#fff" }}>
              <h2>I stopped</h2>
              <p style={{ margin: "6px 0 16px" }}>{t.error ?? "Something went wrong."}</p>
              <button className="btn white" disabled={busy} onClick={() => act(() => retryTask(t.id))}>Try again</button>
            </section>
          )}
          {(t.status === "done" || t.status === "cancelled") && t.result && (
            <section className="card page" style={{ background: t.status === "done" ? "var(--green-soft)" : undefined, boxShadow: "none" }}>
              <h2>{t.status === "done" ? "Done" : "Stopped"}</h2>
              <p style={{ marginTop: 6, whiteSpace: "pre-wrap" }}><Linked text={t.result} /></p>
            </section>
          )}

          <section className="card">
            <div className="between" style={{ marginBottom: 10 }}>
              <h2>{t.goal ? "What I did" : "Steps"}</h2>
              {(working || t.status === "waiting") && t.sources.includes("Its browser") && <Link to="/computer" className="btn quiet">Watch the browser</Link>}
              {(working || asleep || t.status === "waiting") && (
                <button className="btn quiet" disabled={busy} onClick={() => act(() => cancelTask(t.id), "Task stopped.")}>Stop task</button>
              )}
            </div>
            {steps.length === 0 ? (
              <p className="muted">{working ? (t.goal ? "Choosing where to start…" : "Planning the steps…") : "No steps."}</p>
            ) : (
              <ol className="steps">
                {steps.map((s) => {
                  const { cls, label } = stepState(s, asleep);
                  return (
                    <li key={s.id} className={cls}>
                      <span className="dot" aria-hidden="true">
                        {cls === "ok" && (
                          <svg width="16" height="16" viewBox="0 0 16 16"><path d="M3 8.5 6.5 12 13 4.5" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
                        )}
                      </span>
                      <span style={{ flex: 1 }}>{s.name}</span>
                      <span className="muted small">{label}</span>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </div>

        <aside style={{ flex: "1 1 320px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
          <section className="card">
            <h2>Tokens</h2>
            <p style={{ fontFamily: "var(--display)", fontSize: 40, fontWeight: 600, margin: "8px 0 2px" }}>{num(t.tokens)}</p>
            <p className="muted small" style={{ marginBottom: 14 }}>
              {t.cost_usd != null ? `About ${inr(t.cost_usd)}. ` : ""}{t.goal ? `It may spend up to ₹${num(t.goal.limit_inr)}, then it stops and gives you what it has.` : "Planned once with the bigger model; the steps use the smaller one, or no AI at all."}
            </p>
            {!t.goal && t.steps.map((s) => (
              <div key={s.id} style={{ padding: "6px 0" }}>
                <div className="between small" style={{ alignItems: "baseline" }}>
                  <span>{s.name}</span>
                  <span className="muted">{s.status === "done" || s.calls ? (s.tokens ? num(s.tokens) : "Free") : "Not yet"}</span>
                </div>
                <Bar value={s.tokens} max={top} />
              </div>
            ))}
          </section>
          <section className="card">
            <h2 style={{ marginBottom: 8 }}>What I looked at</h2>
            {(t.sources.length ? t.sources : ["Only your request"]).map((s) => (
              <p key={s} className="small" style={{ padding: "6px 0 6px 12px", borderLeft: "3px solid #cfd8ee", marginBottom: 6 }}>{s}</p>
            ))}
          </section>
          {t.status === "done" && !t.skill_id && steps.length > 0 && (
            <section className="card">
              <h2>Do this again?</h2>
              <p className="muted small" style={{ margin: "6px 0 14px" }}>{t.goal ? "Save it as a skill to run it again with one tap, or put it on a schedule." : "A skill repeats these steps without planning them again, which costs less. You can also put it on a schedule."}</p>
              {saved ? (
                <Link to="/skills" className="btn ink">Saved. See it in Skills</Link>
              ) : (
                <button className="btn go" disabled={busy} onClick={() => act(async () => {
                  await createSkill({ name: t.title.slice(0, 80), instructions: t.request, steps: t.goal ? [] : steps.slice(0, 6).map((s) => s.name), schedule: null, bot_id: t.bot_id });
                  setSaved(true);
                })}>
                  Save as a skill
                </button>
              )}
            </section>
          )}
        </aside>
      </div>
      <Toast text={toast} />
    </main>
  );
}
