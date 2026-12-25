import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Chip, ErrorNote, Loading, Toast } from "../components/ui";
import { createSkill, deleteSkill, fetchBots, fetchSettings, findDaysOff, fetchSkills, PlanLimitError, runSkill, updateSettings, updateSkill, type Bot, type Schedule, type Skill, type SkillFields } from "../lib/api";
import { when } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";

// Older browsers say Asia/Calcutta; it is the same zone under its old name.
const HERE = Intl.DateTimeFormat().resolvedOptions().timeZone.replace("Asia/Calcutta", "Asia/Kolkata");
const timeIn = (zone: string) => new Date().toLocaleString("en-GB", { timeZone: zone });
function sameClock(zone: string): boolean {
  try {
    return timeIn(zone) === timeIn(HERE);
  } catch {
    return true; // a zone this browser doesn't know; nothing useful to say
  }
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const clock = (time: string) => {
  const [h = 0, m = 0] = time.split(":").map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
};
const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD
const dayOff = (d: string) => `${new Date(`${d.slice(0, 10)}T12:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}${d.slice(10)}`;

function scheduleText({ days, time, skip }: Schedule): string {
  const key = [...days].sort().join("");
  const which = key === "0123456" ? "Every day" : key === "01234" ? "Every weekday" : key === "56" ? "Weekends" : [...days].sort().map((d) => DAYS[d]).join(", ");
  const off = skip.filter((d) => d.slice(0, 10) >= today()).length;
  return `${which}, ${clock(time)}${off ? `, except ${off} day${off === 1 ? "" : "s"} off` : ""}`;
}

export default function Skills() {
  const navigate = useNavigate();
  const { data, setData, error, loading, reload } = useLoad(async () => {
    const [skills, bots, settings] = await Promise.all([fetchSkills(), fetchBots(), fetchSettings().catch(() => null)]);
    return { skills, bots, zone: settings?.timezone ?? null };
  });
  const { toast, show } = useToast();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState("");
  const [removing, setRemoving] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ at: string; text: string; plan: boolean } | null>(null);

  const setSkills = (f: (s: Skill[]) => Skill[]) => setData((d) => d && { ...d, skills: f(d.skills) });
  const put = (saved: Skill) => setSkills((all) => all.map((s) => (s.id === saved.id ? saved : s)));

  /** Runs one change. True when it worked; otherwise says why next to the card it came from. */
  async function run(at: string, change: () => Promise<void>, done = ""): Promise<boolean> {
    setBusy(true);
    setProblem(null);
    try {
      await change();
      if (done) show(done);
      return true;
    } catch (e) {
      setProblem({ at, text: e instanceof Error ? e.message : "That didn’t work.", plan: e instanceof PlanLimitError });
      return false;
    } finally {
      setBusy(false);
    }
  }
  const why = (at: string) =>
    problem?.at === at && (
      <p role="alert" className="error">
        {problem.text} {problem.plan && <Link to="/settings/plans">See plans</Link>}
      </p>
    );

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>Skills</h1>
          <p className="lead">Teach a bot how you like something done, then run it with one tap or put it on a schedule.</p>
        </div>
        <button className="btn go" onClick={() => { setCreating(!creating); setProblem(null); }} aria-expanded={creating}>New skill</button>
      </div>

      {creating && data && (
        <section className="card page mt">
          <h2 style={{ marginBottom: 14 }}>New skill</h2>
          <SkillForm
            bots={data.bots}
            busy={busy}
            onCancel={() => setCreating(false)}
            onSave={async (fields, botId) => {
              const ok = await run("new", async () => {
                const made = await createSkill({ ...fields, bot_id: botId });
                setSkills((all) => [...all, made]);
              }, "Skill saved.");
              if (ok) setCreating(false);
            }}
          />
          {why("new")}
        </section>
      )}

      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />
      {data?.zone && !sameClock(data.zone) && (data.skills.some((k) => k.schedule) || creating) && (
        <section className="card alert mt">
          <h2>Check your time zone</h2>
          <p style={{ margin: "6px 0 14px" }}>Routines run on {data.zone} time, but this device is on {HERE} time.</p>
          <button className="btn go" disabled={busy} onClick={() => void run("zone", async () => { await updateSettings({ timezone: HERE }); await reload(); }, "Routines now follow this device’s time.")}>
            Use {HERE}
          </button>
          {why("zone")}
        </section>
      )}
      {data && data.skills.length === 0 && !creating && (
        <section className="card mt">
          <h2>No skills yet</h2>
          <p className="muted" style={{ marginTop: 6 }}>Write one here, save one from a finished task, or tell a bot in chat: “every weekday at 8, check my inbox and tell me what matters”.</p>
        </section>
      )}

      {data && (
        <div className="grid mt" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 380px), 1fr))" }}>
          {data.skills.map((k) => {
            const bot = data.bots.find((b) => (k.bot_id ? b.id === k.bot_id : b.is_main));
            return (
              <section key={k.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div className="between" style={{ alignItems: "flex-start" }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <h2 style={{ overflowWrap: "anywhere" }}>{k.name}</h2>
                    <span className="muted">{bot?.name ?? "Jarvis"}</span>
                  </div>
                  {k.schedule && <Chip tone={k.paused ? "fail" : "done"}>{k.paused ? "Paused" : "On"}</Chip>}
                </div>
                {editing === k.id ? (
                  <SkillForm
                    start={k}
                    busy={busy}
                    onCancel={() => setEditing("")}
                    onSave={async (fields) => {
                      if (await run(k.id, async () => put(await updateSkill(k.id, fields)), "Saved.")) setEditing("");
                    }}
                  />
                ) : (
                  <>
                    <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{k.instructions}</p>
                    <div className="small muted">
                      <p>{k.schedule ? scheduleText(k.schedule) : "Only when you ask"}{k.next_run_at && !bot?.paused ? `. Next: ${when(k.next_run_at)}` : ""}</p>
                      {k.last_run_at && (
                        <p>
                          Last run: {when(k.last_run_at)} {k.last_task_id && <Link to={`/tasks/${k.last_task_id}`}>See result</Link>}
                        </p>
                      )}
                    </div>
                    {k.last_error && <p className="small" style={{ overflowWrap: "anywhere" }}>{k.last_error}</p>}
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: "auto" }}>
                      <button className="btn ink" disabled={busy} onClick={() => void run(k.id, async () => { const t = await runSkill(k.id); navigate(`/tasks/${t.id}`); })}>Run now</button>
                      {k.schedule && (
                        <button className="btn quiet" disabled={busy} onClick={() => void run(k.id, async () => put(await updateSkill(k.id, { paused: !k.paused })), k.paused ? "The routine is on again." : "The routine is paused.")}>
                          {k.paused ? "Turn on" : "Pause"}
                        </button>
                      )}
                      <button className="btn quiet" onClick={() => { setEditing(k.id); setProblem(null); }}>Edit</button>
                      {removing !== k.id && <button className="btn quiet" onClick={() => setRemoving(k.id)}>Delete</button>}
                    </div>
                    {removing === k.id && (
                      <div className="stack">
                        <p>Delete “{k.name}”? {k.schedule ? "It will stop running. " : ""}Results it already made stay in Tasks.</p>
                        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                          <button className="btn danger" disabled={busy} onClick={() => void run(k.id, async () => { await deleteSkill(k.id); setSkills((all) => all.filter((s) => s.id !== k.id)); }, "Deleted.")}>Yes, delete it</button>
                          <button className="btn quiet" onClick={() => setRemoving("")}>Keep it</button>
                        </div>
                      </div>
                    )}
                  </>
                )}
                {why(k.id)}
              </section>
            );
          })}
        </div>
      )}
      <p className="muted small mt">
        Each run is a background task: it counts toward your plan’s tasks for the day and its bot’s spending limit. <Link to="/skills/teach">Preview: teach a skill by recording it</Link>
      </p>
      <Toast text={toast} />
    </main>
  );
}

type FormProps = { start?: Skill; bots?: Bot[]; busy: boolean; onSave: (fields: SkillFields, botId: string | null) => Promise<void>; onCancel: () => void };

function SkillForm({ start, bots, busy, onSave, onCancel }: FormProps) {
  const [name, setName] = useState(start?.name ?? "");
  const [instructions, setInstructions] = useState(start?.instructions ?? "");
  const [steps, setSteps] = useState((start?.steps ?? []).join("\n"));
  const [botId, setBotId] = useState("");
  const [scheduled, setScheduled] = useState(!!start?.schedule);
  const [days, setDays] = useState(start?.schedule?.days ?? [0, 1, 2, 3, 4]);
  const [time, setTime] = useState(start?.schedule?.time ?? "08:00");
  const [skip, setSkip] = useState(start?.schedule?.skip ?? []);
  const stepList = steps.split("\n").map((s) => s.trim()).filter(Boolean);

  function submit(e: FormEvent) {
    e.preventDefault();
    void onSave({ name: name.trim(), instructions: instructions.trim(), steps: stepList, schedule: scheduled ? { days, time, skip } : null }, botId || null);
  }

  return (
    <form onSubmit={submit} style={{ display: "grid", gap: 14 }}>
      <label>
        <span className="lbl">Name</span>
        <input className="field" placeholder="Morning inbox check" maxLength={80} required value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label>
        <span className="lbl">What to do</span>
        <textarea className="field" rows={4} maxLength={4000} required placeholder="Read my unread email and tell me what matters, in at most 8 lines. Leave out newsletters." value={instructions} onChange={(e) => setInstructions(e.target.value)} style={{ paddingTop: 12, resize: "vertical" }} />
      </label>
      {bots && bots.length > 1 && (
        <label>
          <span className="lbl">Which bot</span>
          <select className="field" value={botId || bots[0]!.id} onChange={(e) => setBotId(e.target.value)}>
            {bots.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </label>
      )}
      <label>
        <span className="lbl">When</span>
        <select className="field" value={scheduled ? "yes" : "no"} onChange={(e) => setScheduled(e.target.value === "yes")}>
          <option value="no">Only when I ask</option>
          <option value="yes">On a schedule</option>
        </select>
      </label>
      {scheduled && (
        <>
          <div role="group" aria-label="Days" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {DAYS.map((d, i) => (
              <button key={d} type="button" className={days.includes(i) ? "btn ink" : "btn quiet"} style={{ padding: "0 14px" }} aria-pressed={days.includes(i)} onClick={() => setDays(days.includes(i) ? days.filter((x) => x !== i) : [...days, i])}>{d}</button>
            ))}
          </div>
          <label>
            <span className="lbl">Time, in the time zone from Settings</span>
            <input className="field" type="time" required value={time} onChange={(e) => setTime(e.target.value.slice(0, 5))} />
          </label>
          <DaysOff skip={skip} setSkip={setSkip} />
        </>
      )}
      <details open={stepList.length > 0 || undefined}>
        <summary style={{ cursor: "pointer", lineHeight: "44px" }}>Steps (optional)</summary>
        <textarea className="field" rows={3} aria-label="Steps, one per line" placeholder={"Read unread email\nWrite the summary"} value={steps} onChange={(e) => setSteps(e.target.value)} style={{ paddingTop: 12, resize: "vertical" }} />
        <p className="small muted" style={{ marginTop: 6 }}>One per line, up to 6. With steps, a run skips the planning call and costs less.</p>
      </details>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button className="btn go" type="submit" disabled={busy || !name.trim() || !instructions.trim() || stepList.length > 6 || (scheduled && days.length === 0)}>Save</button>
        <button className="btn quiet" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

const addDays = (old: string[], more: string[]) => [...new Map([...old, ...more].map((d) => [d.slice(0, 10), d])).values()].sort();

function DaysOff({ skip, setSkip }: { skip: string[]; setSkip: (days: string[]) => void }) {
  const [day, setDay] = useState("");
  const [about, setAbout] = useState("");
  const [found, setFound] = useState<{ days: string[]; url: string } | null>(null);
  const [looking, setLooking] = useState(false);
  const [problem, setProblem] = useState("");

  async function look() {
    setLooking(true);
    setProblem("");
    setFound(null);
    try {
      const list = await findDaysOff(about.trim());
      if (list.days.length) setFound(list);
      else setProblem("I couldn’t find a list I trust. Try other words, or add the days yourself.");
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Couldn’t look up those days.");
    } finally {
      setLooking(false);
    }
  }

  return (
    <details open={skip.length > 0 || undefined}>
      <summary style={{ cursor: "pointer", lineHeight: "44px" }}>Days off (optional)</summary>
      <div style={{ display: "grid", gap: 12 }}>
        {skip.map((d) => (
          <div key={d} className="between" style={{ flexWrap: "nowrap", gap: 10 }}>
            <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{dayOff(d)}</span>
            <button type="button" className="btn quiet" style={{ flex: "none" }} aria-label={`Remove ${dayOff(d)}`} onClick={() => setSkip(skip.filter((x) => x !== d))}>Remove</button>
          </div>
        ))}
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <input className="field" style={{ flex: "1 1 160px", width: "auto" }} type="date" aria-label="A day off" min={today()} value={day} onChange={(e) => setDay(e.target.value)} />
          <button type="button" className="btn quiet" disabled={!day} onClick={() => { setSkip(addDays(skip, [day])); setDay(""); }}>Add day</button>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <input className="field" style={{ flex: "1 1 160px", width: "auto" }} aria-label="Look up holidays for" placeholder="NSE stock market" maxLength={100} value={about} onChange={(e) => setAbout(e.target.value)} />
          <button type="button" className="btn quiet" disabled={looking || about.trim().length < 2} onClick={() => void look()}>{looking ? "Looking…" : "Find holidays"}</button>
        </div>
        {problem && <p role="alert" className="error">{problem}</p>}
        {found && (
          <div className="card" style={{ background: "#e9eef8", boxShadow: "none" }}>
            <h3>Is this list right?</h3>
            <ul style={{ margin: "8px 0", paddingLeft: 20 }}>{found.days.map((d) => <li key={d}>{dayOff(d)}</li>)}</ul>
            <p className="small muted" style={{ marginBottom: 12, overflowWrap: "anywhere" }}>From <a href={found.url} target="_blank" rel="noopener noreferrer">{found.url}</a>. Check it before you add it.</p>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button type="button" className="btn ink" onClick={() => { setSkip(addDays(skip, found.days)); setFound(null); }}>Add these {found.days.length} days</button>
              <button type="button" className="btn quiet" onClick={() => setFound(null)}>Don’t add</button>
            </div>
          </div>
        )}
      </div>
    </details>
  );
}
