import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Bar, Chip, PreviewNote } from "../components/ui";
import { usePreview, type Bot } from "../lib/preview";

const OWNERS = ["You", "Nisha", "Rahul", "Meera"];

function state(b: Bot): { label: string; tone: "wait" | "run" | "done" | "fail"; computer: string } {
  if (b.paused) return { label: "Paused", tone: "fail", computer: "Asleep" };
  if (b.id === "jarvis") return { label: "Working", tone: "run", computer: "On, browser open" };
  if (b.spent >= b.limit * 0.8) return { label: "Needs you", tone: "wait", computer: "Asleep, wakes when needed" };
  return { label: "Waiting", tone: "done", computer: "Asleep, wakes when needed" };
}

export default function Bots() {
  const { bots, setBots } = usePreview();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState("");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [job, setJob] = useState("");
  const [who, setWho] = useState("Only you");

  const put = (id: string, o: Partial<Bot>) => setBots((all) => all.map((b) => (b.id === id ? { ...b, ...o } : b)));
  const shown = bots.filter((b) => !q || `${b.name} ${b.job} ${b.owner}`.toLowerCase().includes(q.toLowerCase()));

  function create(e: FormEvent) {
    e.preventDefault();
    setBots((all) => [
      ...all,
      { id: `b${Date.now()}`, name: name.trim() || "New bot", job: job.trim() || "Waiting for its first task", owner: "You", shared: who, limit: 100, spent: 0, color: "#6a4ce2", now: "Ready. Give it a task in Chat.", paused: false },
    ]);
    setCreating(false);
    setName("");
    setJob("");
  }

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>Your bots</h1>
          <p className="lead">Each bot has its own cloud computer with a browser, files and a terminal. It keeps working after you close this tab.</p>
        </div>
        <button className="btn go" onClick={() => setCreating(!creating)} aria-expanded={creating}>New bot</button>
      </div>
      <PreviewNote what="Bots" />

      {creating && (
        <form className="card page mt" onSubmit={create} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 230px), 1fr))", gap: 16, alignItems: "end" }}>
          <div>
            <label className="lbl" htmlFor="bn">Name</label>
            <input id="bn" className="field" placeholder="Expenses Bot" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <label className="lbl" htmlFor="bj">What it does</label>
            <input id="bj" className="field" placeholder="Files my expense reports" value={job} onChange={(e) => setJob(e.target.value)} />
          </div>
          <div>
            <label className="lbl" htmlFor="bw">Who can use it</label>
            <select id="bw" className="field" value={who} onChange={(e) => setWho(e.target.value)}>
              <option>Only you</option>
              <option>Product team</option>
              <option>Everyone at work</option>
            </select>
          </div>
          <div style={{ display: "flex", gap: 10 }}>
            <button className="btn go" type="submit">Create bot</button>
            <button className="btn quiet" type="button" onClick={() => setCreating(false)}>Cancel</button>
          </div>
        </form>
      )}

      <input className="field mt" style={{ maxWidth: 420, borderRadius: 25, display: "block" }} aria-label="Search bots" placeholder="Search your team’s bots" value={q} onChange={(e) => setQ(e.target.value)} />

      <div className="grid" style={{ marginTop: 20, gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 380px), 1fr))" }}>
        {shown.map((b) => {
          const st = state(b);
          const pct = b.spent / b.limit;
          return (
            <section key={b.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                <span className="avatar" aria-hidden="true" style={{ width: 52, height: 52, borderRadius: "18px 18px 18px 6px", background: b.color, fontFamily: "var(--display)", fontSize: 24 }}>{b.name[0]}</span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <h2>{b.name}</h2>
                  <span className="muted">{b.job}</span>
                </div>
                <Chip tone={st.tone}>{st.label}</Chip>
              </div>
              <p>{b.paused ? "Paused. Nothing runs until you start it again." : b.now}</p>
              <div style={{ display: "grid", gridTemplateColumns: "120px minmax(0, 1fr)", gap: "6px 12px", fontSize: 15 }}>
                <span className="muted">Computer</span><span>{st.computer}</span>
                <span className="muted">Owner</span><span>{b.owner}</span>
                <span className="muted">Who can use it</span><span>{b.shared}</span>
              </div>
              <div>
                <div className="between small" style={{ alignItems: "baseline" }}>
                  <span>Spent today</span>
                  <span>₹{b.spent} of ₹{b.limit}</span>
                </div>
                <Bar value={b.spent} max={b.limit} color={pct >= 0.8 ? "#ff7a59" : undefined} />
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                <Link to={`/bots/${b.id}/computer`} className="btn ink">Open its computer</Link>
                <button className="btn quiet" onClick={() => setOpen(open === b.id ? "" : b.id)} aria-expanded={open === b.id}>Settings</button>
              </div>
              {open === b.id && (
                <div className="page" style={{ paddingTop: 14, borderTop: "1px solid var(--line)", display: "grid", gap: 14 }}>
                  <div>
                    <label className="lbl" htmlFor={`l${b.id}`}>Daily spending limit</label>
                    <select id={`l${b.id}`} className="field" value={b.limit} onChange={(e) => put(b.id, { limit: Number(e.target.value) })}>
                      {[50, 100, 250, 1000].map((n) => (
                        <option key={n} value={n}>₹{n.toLocaleString("en-IN")} a day</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="lbl" htmlFor={`o${b.id}`}>Owner</label>
                    <select id={`o${b.id}`} className="field" value={b.owner} onChange={(e) => put(b.id, { owner: e.target.value })}>
                      {OWNERS.map((o) => <option key={o}>{o}</option>)}
                    </select>
                    <p className="muted small" style={{ marginTop: 6 }}>Changing the owner hands over the bot, its memory and its sign-ins.</p>
                  </div>
                  <button className="btn quiet" style={{ justifySelf: "start" }} onClick={() => put(b.id, { paused: !b.paused })}>
                    {b.paused ? "Start again" : "Pause this bot"}
                  </button>
                </div>
              )}
            </section>
          );
        })}
      </div>
      {shown.length === 0 && <p className="muted">No bots match that search.</p>}
    </main>
  );
}
