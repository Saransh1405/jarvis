import { useState } from "react";
import { Link } from "react-router-dom";
import { PreviewNote } from "../components/ui";
import { num } from "../lib/format";
import { usePreview } from "../lib/preview";

const SCHEDULES = ["Only when I ask", "Every day, 8:00 am", "Mondays, 9:00 am", "Fridays, 6:00 pm"];
// day index (0 = Sunday) or null for every day, time label, sort order
const RULE: Record<string, [number | null, string, number]> = {
  "Every day, 8:00 am": [null, "8:00 am", 0],
  "Mondays, 9:00 am": [1, "9:00 am", 1],
  "Fridays, 6:00 pm": [5, "6:00 pm", 2],
};

export default function Skills() {
  const { skills, setSkills } = usePreview();
  const [ran, setRan] = useState("");
  const week = Array.from({ length: 7 }, (_, i) => {
    const d = new Date();
    d.setDate(d.getDate() + i);
    const runs = skills
      .filter((k) => RULE[k.when] && (RULE[k.when][0] === null || RULE[k.when][0] === d.getDay()))
      .sort((a, b) => RULE[a.when][2] - RULE[b.when][2]);
    return { label: d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric" }), runs };
  });

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>Done once, nearly free after that</h1>
          <p className="lead">Skills repeat a task’s steps without re-planning, so they use a fraction of the tokens.</p>
        </div>
        <Link to="/skills/teach" className="btn go">Teach me a task</Link>
      </div>
      <PreviewNote what="Skills" />

      <section className="card mt">
        <h2 style={{ marginBottom: 14 }}>Coming up this week</h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: 10 }}>
          {week.map((d) => (
            <div key={d.label} style={{ minHeight: 110, padding: 12, borderRadius: 16, background: "#f4f6fb" }}>
              <strong style={{ fontWeight: 600 }}>{d.label}</strong>
              {d.runs.length === 0 && <p className="muted small">Nothing</p>}
              {d.runs.map((k) => (
                <p key={k.id} className="small" style={{ marginTop: 6, padding: "6px 8px", borderRadius: 10, background: RULE[k.when][0] === null ? "#e9eef8" : "var(--blue-soft)" }}>
                  {RULE[k.when][1]} · {k.name}
                </p>
              ))}
            </div>
          ))}
        </div>
      </section>

      <div className="grid mt">
        {skills.map((k) => (
          <section key={k.id} className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <h2>{k.name}</h2>
            <p className="muted small">
              {k.steps} steps · first run {num(k.first)} tokens · now {k.again ? num(k.again) : "no"} tokens · run {k.runs} time{k.runs === 1 ? "" : "s"}
            </p>
            <div>
              <label className="lbl" htmlFor={`s${k.id}`}>When</label>
              <select id={`s${k.id}`} className="field" value={k.when} onChange={(e) => setSkills((all) => all.map((x) => (x.id === k.id ? { ...x, when: e.target.value } : x)))}>
                {SCHEDULES.map((s) => <option key={s}>{s}</option>)}
              </select>
            </div>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button
                className="btn ink"
                onClick={() => {
                  setSkills((all) => all.map((x) => (x.id === k.id ? { ...x, runs: x.runs + 1 } : x)));
                  setRan(k.id);
                }}
              >
                {ran === k.id ? "Ran just now" : "Run now"}
              </button>
              <button className="btn quiet" onClick={() => setSkills((all) => all.filter((x) => x.id !== k.id))}>Delete</button>
            </div>
          </section>
        ))}
      </div>
    </main>
  );
}
