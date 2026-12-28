import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  cancelTask, fetchTask, improveSkill, isTaskWorking, PlanLimitError, retryTask, runSkill, UnauthorizedError, updateSkill, watchTask,
  type Bot, type Improved, type Skill, type TaskItem,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { when } from "../lib/format";
import { SkillForm } from "../pages/Skills";
import { byItself, startText } from "./Schedule";
import RoutineAddress from "./RoutineAddress";
import TaskAsk from "./TaskAsk";
import { Chip, Loading, Report } from "./ui";

/** One of a bot's routines: try it, say what to change, try again, and turn it on. */
export default function RoutineCard({ skill, bot, onChange, show }: { skill: Skill; bot: Bot; onChange: (s: Skill) => void; show: (text: string) => void }) {
  const { signOut } = useAuth();
  const [task, setTask] = useState<TaskItem | null>(null);
  const [loading, setLoading] = useState(Boolean(skill.last_task_id));
  const [feedback, setFeedback] = useState("");
  const [offer, setOffer] = useState<Improved | null>(null);
  const [changed, setChanged] = useState(false); // the instructions are newer than the result shown
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState<{ text: string; plan: boolean } | null>(null);
  const [lost, setLost] = useState(0); // counts dropped connections, to follow the task again
  const taskId = task?.id ?? skill.last_task_id;
  const working = task ? isTaskWorking(task.status) : false;
  const off = byItself(skill) && skill.paused;

  const first = useRef(skill.last_task_id);
  useEffect(() => {
    if (!first.current) return;
    fetchTask(first.current).then(setTask, () => {}).finally(() => setLoading(false)); // an old result may be gone; trying it still works
  }, []);
  useEffect(() => {
    if (!working || !taskId) return;
    const stop = new AbortController();
    let again: ReturnType<typeof setTimeout> | undefined;
    watchTask(taskId, setTask, stop.signal).catch((e) => {
      if (stop.signal.aborted) return;
      if (e instanceof UnauthorizedError) signOut();
      else again = setTimeout(() => fetchTask(taskId).then(setTask, () => {}).finally(() => setLost((n) => n + 1)), 3000);
    });
    return () => { stop.abort(); clearTimeout(again); };
  }, [taskId, working, lost, signOut]);

  async function run(what: string, work: () => Promise<void>) {
    setBusy(what);
    setProblem(null);
    try {
      await work();
    } catch (e) {
      if (e instanceof UnauthorizedError) signOut();
      else setProblem({ text: e instanceof Error ? e.message : "That didn’t work.", plan: e instanceof PlanLimitError });
    } finally {
      setBusy("");
    }
  }
  async function start() {
    setTask(await runSkill(skill.id));
    setChanged(false);
  }
  const ask = (e: FormEvent) => {
    e.preventDefault();
    void run("improve", async () => setOffer(await improveSkill(skill.id, feedback.trim())));
  };
  const accept = () => run("save", async () => {
    onChange(await updateSkill(skill.id, { instructions: offer!.instructions.trim(), steps: offer!.steps }));
    setOffer(null);
    setFeedback("");
    setChanged(true);
    await start();
  });
  const turn = (on: boolean) => run("turn", async () => {
    const saved = await updateSkill(skill.id, { paused: !on });
    onChange(saved);
    show(on ? `It’s on.${saved.next_run_at ? ` Next run: ${when(saved.next_run_at)}` : ""}` : "It’s off.");
  });
  /** For a task's own buttons: yes, no, stop. */
  const act = (work: () => Promise<unknown>, done?: string) => void run("task", async () => {
    await work();
    if (done) show(done);
    setTask(await fetchTask(taskId!));
  });

  const step = task?.steps.find((s) => s.status === "running");
  const same = offer !== null && offer.instructions.trim() === skill.instructions && offer.steps.join("\n") === skill.steps.join("\n");
  const tried = task !== null && (task.status === "done" || Boolean(task.result));

  return (
    <section className="card" style={{ display: "grid", gap: 16, minWidth: 0 }} aria-label={skill.name}>
      <div className="between" style={{ alignItems: "flex-start" }}>
        <div style={{ minWidth: 0, flex: 1 }}>
          <h2 style={{ overflowWrap: "anywhere" }}>{skill.name}</h2>
          <p className="muted">{startText(skill)}{skill.trigger_now && `. Last price: ${skill.trigger_now}`}{skill.next_run_at && !bot.paused ? `. Next: ${when(skill.next_run_at)}` : ""}</p>
        </div>
        {byItself(skill) && <Chip tone={skill.paused ? "sleep" : "done"}>{skill.paused ? "Off" : "On"}</Chip>}
      </div>

      {editing ? (
        <SkillForm start={skill} busy={busy === "edit"} onCancel={() => setEditing(false)} onSave={async (fields) => {
          await run("edit", async () => {
            const saved = await updateSkill(skill.id, fields);
            setChanged(changed || saved.instructions !== skill.instructions);
            onChange(saved);
            setOffer(null);
            setEditing(false);
          });
        }} />
      ) : (
        <details>
          <summary style={{ cursor: "pointer", lineHeight: "44px" }}>What it does each time</summary>
          <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{skill.instructions}</p>
          <button className="btn quiet" style={{ marginTop: 12 }} onClick={() => setEditing(true)}>Edit it or what starts it</button>
        </details>
      )}
      {skill.last_error && !working && <p className="small" style={{ overflowWrap: "anywhere" }}>{skill.last_error}</p>}

      {skill.trigger?.kind === "webhook" && !editing && <RoutineAddress skill={skill} onMade={onChange} />}
      {loading && <Loading label="Loading the last result" />}
      {working && (
        <div role="status" style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
          <div className="spin" />
          <p style={{ flex: 1, minWidth: 160, overflowWrap: "anywhere" }}>{step?.name ?? "Getting started"}</p>
          <button className="btn quiet" disabled={busy !== ""} onClick={() => act(() => cancelTask(task!.id), "Stopped.")}>Stop</button>
        </div>
      )}
      {task?.status === "waiting" && task.pending_action && <TaskAsk ask={task.pending_action} busy={busy !== ""} act={act} />}
      {task?.status === "watching" && <p>It’s waiting for an email reply. <Link to={`/tasks/${task.id}`}>See the task</Link></p>}
      {task?.status === "failed" && (
        <div role="alert">
          <h3>It stopped</h3>
          <p style={{ overflowWrap: "anywhere" }}>{task.error ?? "Something went wrong."}</p>
          <button className="btn quiet" style={{ marginTop: 12 }} disabled={busy !== ""} onClick={() => act(() => retryTask(task.id))}>Carry on from there</button>
        </div>
      )}
      {task?.status === "cancelled" && !task.result && <p className="muted">You stopped the last try.</p>}
      {tried && !working && (
        <div>
          <div className="between" style={{ marginBottom: 8 }}>
            <h3>{changed ? "Result before your change" : "Last result"}</h3>
            <Link to={`/tasks/${task.id}`} className="small">{when(task.finished_at ?? task.updated_at)}, see how</Link>
          </div>
          <div tabIndex={0} role="region" aria-label={`Result of ${skill.name}`} style={{ maxHeight: 420, overflowY: "auto", padding: 16, borderRadius: 16, background: "var(--green-soft)" }}>
            <Report text={task.result ?? "Done."} />
          </div>
        </div>
      )}
      {!task && !loading && <p>{skill.trigger?.kind === "webhook" ? "Send a test from your other app, then try it on what was sent. The result shows up here." : skill.trigger?.kind === "github" ? "Try it on the newest one that fits. The result shows up here." : skill.trigger?.kind === "linear" ? "Try it on the newest issue that fits. The result shows up here." : skill.trigger?.kind === "notion" ? "Try it on what is in Notion now. The result shows up here." : skill.trigger?.kind === "page" ? "Try it on the page as it is now. The result shows up here." : skill.trigger ? "Try it on the newest email that fits. The result shows up here." : skill.schedule ? "Try it once before you turn it on. The result shows up here." : "Try it. The result shows up here."}</p>}

      {tried && !working && !offer && !editing && (
        <form onSubmit={ask} style={{ display: "grid", gap: 10 }}>
          <label>
            <span className="lbl">Not quite right? Say what to change</span>
            <textarea className="field" rows={2} maxLength={1000} disabled={busy !== ""} placeholder="Shorter, and only large companies" value={feedback} onChange={(e) => setFeedback(e.target.value)} style={{ paddingTop: 12, resize: "vertical" }} />
          </label>
          {feedback.trim().length > 1 && <button className="btn ink" style={{ justifySelf: "start" }} type="submit" disabled={busy !== ""}>{busy === "improve" ? "Changing the instructions…" : "Change it"}</button>}
        </form>
      )}
      {offer && (
        <div style={{ display: "grid", gap: 12 }}>
          {offer.note && <p role="status" style={{ overflowWrap: "anywhere" }}>{offer.note}</p>}
          {!same && (
            <label>
              <span className="lbl">New instructions. Check them before it tries again</span>
              <textarea className="field" rows={6} maxLength={4000} disabled={busy !== ""} value={offer.instructions} onChange={(e) => setOffer({ ...offer, instructions: e.target.value })} style={{ paddingTop: 12, resize: "vertical" }} />
            </label>
          )}
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            {!same && <button className="btn go" disabled={busy !== "" || !offer.instructions.trim()} onClick={() => void accept()}>{busy === "save" ? "Saving…" : "Save and try again"}</button>}
            <button className="btn quiet" disabled={busy !== ""} onClick={() => setOffer(null)}>{same ? "OK" : "Keep it as it was"}</button>
          </div>
        </div>
      )}

      {problem && <p role="alert" className="error">{problem.text} {problem.plan && <Link to="/settings/plans">See plans</Link>}</p>}
      {!offer && !editing && (
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {off && tried && !changed && !working && <button className="btn go" disabled={busy !== ""} onClick={() => void turn(true)}>Turn it on</button>}
          {!working && task?.status !== "waiting" && <button className={tried && !changed ? "btn quiet" : "btn go"} disabled={busy !== "" || loading} onClick={() => void run("start", start)}>{busy === "start" ? "Starting…" : tried ? "Try again" : "Try it now"}</button>}
          {off && (!tried || changed || working) && <button className="btn quiet" disabled={busy !== ""} onClick={() => void turn(true)}>Turn it on</button>}
          {byItself(skill) && !skill.paused && <button className="btn quiet" disabled={busy !== ""} onClick={() => void turn(false)}>Turn it off</button>}
        </div>
      )}
    </section>
  );
}
