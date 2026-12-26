import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { BotInputs, Rules } from "../components/BotInputs";
import { Bar, Chip, ErrorNote, Loading, Toast } from "../components/ui";
import { deleteBot, fetchBots, fetchTasks, isTaskWorking, REPLY, updateBot, type Bot, type BotFields, type TaskItem, type TaskTone } from "../lib/api";
import { num } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";

const overLimit = (b: Bot) => b.daily_limit_inr != null && b.spent_today_inr >= b.daily_limit_inr;

function state(b: Bot, tasks: TaskItem[]): { label: string; tone: TaskTone; now: string } {
  const waiting = tasks.find((t) => t.status === "waiting");
  const working = tasks.filter((t) => isTaskWorking(t.status));
  if (b.paused) return { label: "Paused", tone: "fail", now: "Nothing runs until you start it again." };
  if (waiting) return { label: "Needs you", tone: "wait", now: `${waiting.pending_action?.tool_name === REPLY ? "A reply came" : "Waiting for your OK"}: ${waiting.title}` };
  if (overLimit(b)) return { label: "Limit reached", tone: "fail", now: "It can carry on after midnight, or raise its limit in Settings." };
  if (working.length) return { label: "Working", tone: "run", now: working.length > 1 ? `${working[0]!.title}, and ${working.length - 1} more` : working[0]!.title };
  const asleep = tasks.find((t) => t.status === "watching");
  if (asleep) return { label: "Waiting", tone: "sleep", now: `Waiting for a reply: ${asleep.title}` };
  return { label: "Ready", tone: "done", now: "Nothing running. Chat with it or give it a task." };
}

export default function Bots() {
  const { data, setData, error, loading, reload } = useLoad(async () => {
    const [bots, tasks] = await Promise.all([fetchBots(), fetchTasks()]);
    return { bots, tasks };
  });
  const { toast, show } = useToast();
  const [open, setOpen] = useState("");
  const [removing, setRemoving] = useState("");
  const [busy, setBusy] = useState(false);

  const setBots = (f: (b: Bot[]) => Bot[]) => setData((d) => d && { ...d, bots: f(d.bots) });

  /** Runs one change. True when it worked. */
  async function run(change: () => Promise<void>, done: string): Promise<boolean> {
    setBusy(true);
    try {
      await change();
      show(done);
      return true;
    } catch (e) {
      show(e instanceof Error ? e.message : "That didn’t work.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  const change = (b: Bot, patch: Parameters<typeof updateBot>[1], done: string) =>
    run(async () => {
      const saved = await updateBot(b.id, patch);
      setBots((all) => all.map((x) => (x.id === b.id ? saved : x)));
    }, done);

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>Your bots</h1>
          <p className="lead">Give a bot one job. It keeps its own chats, memory and tasks, and stops at the daily limit you set.</p>
        </div>
        <Link to="/bots/new" className="btn go">New bot</Link>
      </div>

      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />

      {data && (
        <div className="grid mt" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 380px), 1fr))" }}>
          {data.bots.map((b) => {
            const st = state(b, data.tasks.filter((t) => (b.is_main ? !t.bot_id : t.bot_id === b.id)));
            const link = b.is_main ? "" : `?bot=${encodeURIComponent(b.id)}`;
            return (
              <section key={b.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                  <span className="avatar" aria-hidden="true" style={{ width: 52, height: 52, borderRadius: "18px 18px 18px 6px", background: b.color, fontFamily: "var(--display)", fontSize: 24 }}>{b.name[0]?.toUpperCase()}</span>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <h2 style={{ overflowWrap: "anywhere" }}><Link to={`/bots/${encodeURIComponent(b.id)}`}>{b.name}</Link></h2>
                    <span className="muted" style={{ overflowWrap: "anywhere" }}>{b.job || (b.is_main ? "Your main bot" : "No job set yet")}</span>
                  </div>
                  <Chip tone={st.tone}>{st.label}</Chip>
                </div>
                <p style={{ overflowWrap: "anywhere" }}>{st.now}</p>
                <div>
                  <div className="between small" style={{ alignItems: "baseline" }}>
                    <span>Spent today</span>
                    <span>₹{b.spent_today_inr.toFixed(2)}{b.daily_limit_inr != null ? ` of ₹${num(b.daily_limit_inr)}` : ", no limit"}</span>
                  </div>
                  {b.daily_limit_inr != null && <Bar value={b.spent_today_inr} max={b.daily_limit_inr} color={b.spent_today_inr >= b.daily_limit_inr * 0.8 ? "#ff7a59" : undefined} />}
                  {b.unpriced_calls > 0 && (
                    <p className="small muted" style={{ marginTop: 6 }}>
                      {b.unpriced_calls} model {b.unpriced_calls === 1 ? "call isn’t" : "calls aren’t"} counted here, because we don’t know that model’s price. The daily limit can’t stop {b.unpriced_calls === 1 ? "it" : "them"}.
                    </p>
                  )}
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: "auto" }}>
                  <Link to={`/chat${link}`} className="btn go">Chat</Link>
                  <Link to={`/tasks${link}`} className="btn quiet">Give it a task</Link>
                  <Link to={`/findings${link}`} className="btn quiet">What it found</Link>
                  <Link to={`/bots/${encodeURIComponent(b.id)}`} className="btn quiet">Routines</Link>
                  <button className="btn quiet" onClick={() => { setOpen(open === b.id ? "" : b.id); setRemoving(""); }} aria-expanded={open === b.id}>Settings</button>
                </div>
                {open === b.id && (
                  <div className="page" style={{ paddingTop: 14, borderTop: "1px solid var(--line)", display: "grid", gap: 16 }}>
                    <BotForm
                      start={b}
                      busy={busy}
                      onCancel={() => setOpen("")}
                      onSave={async (fields) => {
                        if (await change(b, fields, "Saved.")) setOpen("");
                      }}
                    />
                    <div>
                      <h3>What it may do</h3>
                      <Rules rules={b.rules} busy={busy} onChange={(id, choice) => void change(b, { rules: { [id]: choice } }, "Saved.")} />
                    </div>
                    <div style={{ display: "flex", gap: 18, flexWrap: "wrap", alignItems: "center" }}>
                      <Link to={`/memory${link}`} className="link">What it remembers</Link>
                      <Link to="/computer" className="link">Its computer</Link>
                    </div>
                    {!b.is_main && (
                      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                        <button className="btn quiet" disabled={busy} onClick={() => void change(b, { paused: !b.paused }, b.paused ? `${b.name} is running again.` : `${b.name} is paused.`)}>
                          {b.paused ? "Start again" : "Pause this bot"}
                        </button>
                        {removing !== b.id && <button className="btn quiet" onClick={() => setRemoving(b.id)}>Delete</button>}
                      </div>
                    )}
                    {removing === b.id && (
                      <div className="stack">
                        <p>Delete {b.name} with all its chats, memories, tasks and skills? This can’t be undone.</p>
                        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                          <button
                            className="btn danger"
                            disabled={busy}
                            onClick={() => void run(async () => {
                              await deleteBot(b.id);
                              setBots((all) => all.filter((x) => x.id !== b.id));
                            }, `${b.name} is deleted.`)}
                          >
                            Yes, delete it
                          </button>
                          <button className="btn quiet" onClick={() => setRemoving("")}>Keep it</button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
      <Toast text={toast} />
    </main>
  );
}

type FormProps = { start: Bot; busy: boolean; onSave: (fields: BotFields) => Promise<void>; onCancel: () => void };

function BotForm({ start, busy, onSave, onCancel }: FormProps) {
  const [f, setF] = useState<BotFields>({ name: start.name, job: start.job, color: start.color, daily_limit_inr: start.daily_limit_inr, run_limit_inr: start.run_limit_inr });

  function submit(e: FormEvent) {
    e.preventDefault();
    void onSave({ ...f, name: f.name.trim(), job: f.job.trim() });
  }

  return (
    <form onSubmit={submit} style={{ display: "grid", gap: 14 }}>
      <BotInputs value={f} onChange={setF} />
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button className="btn go" type="submit" disabled={busy || !f.name.trim()}>Save</button>
        <button className="btn quiet" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
