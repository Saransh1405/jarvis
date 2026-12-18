import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { PreviewNote } from "../components/ui";
import { usePreview } from "../lib/preview";

const STEPS: [string, string | null][] = [
  ["Open the expenses portal", null],
  ["Click “New report”", null],
  ["Type the trip name", "Trip name"],
  ["Upload the receipt", "Receipt"],
  ["Choose the cost centre", "Cost centre"],
  ["Press “Submit for approval”", null],
];

export default function Teach() {
  const { setSkills } = usePreview();
  const [phase, setPhase] = useState<"idle" | "rec" | "review" | "saved">("idle");
  const [seen, setSeen] = useState(0);
  const [secs, setSecs] = useState(0);
  const [name, setName] = useState("File an expense report");

  useEffect(() => {
    if (phase !== "rec") return;
    const t = setInterval(() => {
      setSecs((s) => s + 1);
      setSeen((n) => Math.min(STEPS.length, n + (Math.random() < 0.35 ? 1 : 0)));
    }, 1000);
    return () => clearInterval(t);
  }, [phase]);

  function save(e: FormEvent) {
    e.preventDefault();
    setSkills((all) => [...all, { id: `k${Date.now()}`, name: name.trim() || "New skill", steps: STEPS.length, first: 2600, again: 0, when: "Only when I ask", runs: 0 }]);
    setPhase("saved");
  }

  const list = (n: number) =>
    STEPS.slice(0, n).map(([text, field], i) => (
      <div key={text} className="list-row page" style={{ flexWrap: "wrap" }}>
        <span className="muted" style={{ width: 26 }}>{i + 1}</span>
        <span style={{ flex: "1 1 220px" }}>{text}</span>
        {phase === "review" && field && <span className="vary">{field}</span>}
      </div>
    ));

  return (
    <main className="page" style={{ maxWidth: 980, margin: "0 auto" }}>
      <Link to="/skills" className="btn quiet" style={{ marginBottom: 22 }}>All skills</Link>
      <h1>Show me once</h1>
      <p className="lead">Record yourself doing a task on any website. I’ll turn it into a skill I can repeat. Nothing to connect or set up.</p>
      <PreviewNote what="Recording" />

      {phase === "idle" && (
        <section className="card mt page">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 220px), 1fr))", gap: 20 }}>
            {["Start recording, then do the task as you normally would.", "Talk me through anything tricky, if you like.", "Stop, check the steps I picked up, and save."].map((t, i) => (
              <div key={t}>
                <strong style={{ fontFamily: "var(--display)", fontSize: 34, color: "var(--blue)" }}>{i + 1}</strong>
                <p>{t}</p>
              </div>
            ))}
          </div>
          <button className="btn danger" style={{ marginTop: 24 }} onClick={() => { setPhase("rec"); setSeen(1); setSecs(0); }}>Start recording</button>
        </section>
      )}

      {phase === "rec" && (
        <section className="card mt page">
          <div className="between" style={{ alignItems: "center" }}>
            <span style={{ display: "flex", alignItems: "center", gap: 12, fontSize: 20, fontWeight: 600 }}>
              <i className="rec" aria-hidden="true" />Recording {Math.floor(secs / 60)}:{String(secs % 60).padStart(2, "0")}
            </span>
            <button className="btn ink" onClick={() => { setSeen(STEPS.length); setPhase("review"); }}>Stop recording</button>
          </div>
          <h2 style={{ margin: "24px 0 6px" }}>Steps I’ve picked up</h2>
          {list(seen)}
        </section>
      )}

      {phase === "review" && (
        <form className="card mt page" onSubmit={save}>
          <label className="lbl" htmlFor="sn">Skill name</label>
          <input id="sn" className="field" style={{ fontSize: 19 }} value={name} onChange={(e) => setName(e.target.value)} />
          <h2 style={{ margin: "26px 0 6px" }}>The steps</h2>
          <p className="muted small" style={{ marginBottom: 8 }}>Blue boxes change every time. I’ll ask for them, or find them in your email.</p>
          {list(STEPS.length)}
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 22 }}>
            <button className="btn go" type="submit">Save skill</button>
            <button className="btn quiet" type="button" onClick={() => { setPhase("rec"); setSeen(1); setSecs(0); }}>Record again</button>
          </div>
        </form>
      )}

      {phase === "saved" && (
        <section className="card mt page" style={{ background: "var(--green-soft)", boxShadow: "none" }}>
          <h2>Saved as a skill</h2>
          <p style={{ margin: "6px 0 16px" }}>Ask me to “{name}” any time, or put it on a schedule.</p>
          <Link to="/skills" className="btn ink">See it in Skills</Link>
        </section>
      )}
    </main>
  );
}
