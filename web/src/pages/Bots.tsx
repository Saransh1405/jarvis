import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Bar, Chip, ErrorNote, Loading, Toast } from "../components/ui";
import { createBot, deleteBot, fetchBots, fetchTasks, isTaskWorking, REPLY, updateBot, type Bot, type BotFields, type RuleChoice, type TaskItem, type TaskTone } from "../lib/api";
import { num } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";

const COLORS = ["#6a4ce2", "#e0663f", "#1a9a8a", "#b83280", "#2038d6", "#8a6d1f"];
const RUN_LIMITS = [2, 5, 10, 25, 50, 100];
const LIMITS = [10, 25, 50, 100, 250, 500, 1000];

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
  const [creating, setCreating] = useState(false);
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
        <button className="btn go" onClick={() => setCreating(!creating)} aria-expanded={creating}>New bot</button>
      </div>

      {creating && data && (
        <section className="card page mt">
          <h2 style={{ marginBottom: 14 }}>New bot</h2>
          <BotForm
            start={{ name: "", job: "", color: COLORS[(data.bots.length - 1) % COLORS.length]!, daily_limit_inr: 50, run_limit_inr: 10 }}
            save="Create bot"
            busy={busy}
            onCancel={() => setCreating(false)}
            onSave={async (fields) => {
              const ok = await run(async () => {
                const made = await createBot(fields);
                setBots((all) => [...all, made]);
              }, `${fields.name} is ready.`);
              if (ok) setCreating(false);
            }}
          />
        </section>
      )}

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
                    <h2 style={{ overflowWrap: "anywhere" }}>{b.name}</h2>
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
                  <button className="btn quiet" onClick={() => { setOpen(open === b.id ? "" : b.id); setRemoving(""); }} aria-expanded={open === b.id}>Settings</button>
                </div>
                {open === b.id && (
                  <div className="page" style={{ paddingTop: 14, borderTop: "1px solid var(--line)", display: "grid", gap: 16 }}>
                    <BotForm
                      start={b}
                      save="Save"
                      busy={busy}
                      onCancel={() => setOpen("")}
                      onSave={async (fields) => {
                        if (await change(b, fields, "Saved.")) setOpen("");
                      }}
                    />
                    <Rules bot={b} busy={busy} onChange={(id, choice) => void change(b, { rules: { [id]: choice } }, "Saved.")} />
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

function Rules({ bot, busy, onChange }: { bot: Bot; busy: boolean; onChange: (id: string, choice: RuleChoice) => void }) {
  return (
    <div>
      <h3>What it may do</h3>
      {bot.rules.map((r) => (
        <div key={r.id} style={{ padding: "8px 0" }}>
          <label style={{ display: "flex", flexWrap: "wrap", gap: "4px 12px", alignItems: "center" }}>
            <span style={{ flex: "1 1 150px" }}>{r.label}</span>
            <select className="field" style={{ width: "auto", flex: "0 1 170px" }} disabled={busy} value={r.choice} onChange={(e) => onChange(r.id, e.target.value as RuleChoice)}>
              {!r.locked && <option value="allow">Always allow</option>}
              <option value="ask">Ask first</option>
              <option value="never">Never</option>
            </select>
          </label>
          {r.choice === "allow" && r.warning && <p className="small muted">{r.warning}</p>}
        </div>
      ))}
    </div>
  );
}

type FormProps = { start: BotFields; save: string; busy: boolean; onSave: (fields: BotFields) => Promise<void>; onCancel: () => void };

function BotForm({ start, save, busy, onSave, onCancel }: FormProps) {
  const [f, setF] = useState<BotFields>({ name: start.name, job: start.job, color: start.color, daily_limit_inr: start.daily_limit_inr, run_limit_inr: start.run_limit_inr });
  const limits = [...new Set([...LIMITS, ...(start.daily_limit_inr != null ? [start.daily_limit_inr] : [])])].sort((a, b) => a - b);
  const runLimits = [...new Set([...RUN_LIMITS, start.run_limit_inr])].sort((a, b) => a - b);

  function submit(e: FormEvent) {
    e.preventDefault();
    void onSave({ ...f, name: f.name.trim(), job: f.job.trim() });
  }

  return (
    <form onSubmit={submit} style={{ display: "grid", gap: 14 }}>
      <label>
        <span className="lbl">Name</span>
        <input className="field" placeholder="Expenses Bot" maxLength={40} required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      </label>
      <label>
        <span className="lbl">Its job</span>
        <textarea className="field" rows={3} maxLength={500} placeholder="Track my bills and tell me what’s due. Always ask before emailing anyone." value={f.job} onChange={(e) => setF({ ...f, job: e.target.value })} style={{ paddingTop: 12, resize: "vertical" }} />
      </label>
      <label>
        <span className="lbl">Daily spending limit</span>
        <select className="field" value={f.daily_limit_inr ?? ""} onChange={(e) => setF({ ...f, daily_limit_inr: e.target.value ? Number(e.target.value) : null })}>
          <option value="">No limit</option>
          {limits.map((n) => <option key={n} value={n}>₹{num(n)} a day</option>)}
        </select>
      </label>
      <label>
        <span className="lbl">Most one task may cost</span>
        <select className="field" value={f.run_limit_inr} onChange={(e) => setF({ ...f, run_limit_inr: Number(e.target.value) })}>
          {runLimits.map((n) => <option key={n} value={n}>₹{num(n)}</option>)}
        </select>
        <span className="muted small">For open-ended work, like research. It stops there and gives you what it has.</span>
      </label>
      <div role="group" aria-label="Colour" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {COLORS.map((c, i) => (
          <button key={c} type="button" aria-label={`Colour ${i + 1}`} aria-pressed={f.color === c} onClick={() => setF({ ...f, color: c })} style={{ width: 44, height: 44, borderRadius: 16, background: c, border: "3px solid #fff", outline: f.color === c ? "3px solid var(--ink)" : "none", cursor: "pointer" }} />
        ))}
      </div>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button className="btn go" type="submit" disabled={busy || !f.name.trim()}>{save}</button>
        <button className="btn quiet" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}
