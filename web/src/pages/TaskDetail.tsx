import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Bar, Chip, PreviewNote } from "../components/ui";
import { num } from "../lib/format";
import { usePreview, usedTokens, type Task } from "../lib/preview";
import { STATUS_LABEL } from "./Tasks";

export default function TaskDetail() {
  const { id } = useParams();
  const { tasks, setTasks, skills, setSkills } = usePreview();
  const t = tasks.find((x) => x.id === id);
  const [mail, setMail] = useState(t?.ask?.kind === "mail" ? t.ask.text : "");

  // A running task moves forward every few seconds so the page shows progress.
  useEffect(() => {
    if (!t || t.status !== "run") return;
    const timer = setInterval(() => {
      setTasks((all) =>
        all.map((x) => {
          if (x.id !== t.id || x.status !== "run") return x;
          const at = x.at + 1;
          return at >= x.steps.length ? { ...x, at, status: "done", result: x.result ?? "Finished. The write-up is in Files." } : { ...x, at };
        }),
      );
    }, 2600);
    return () => clearInterval(timer);
  }, [t?.id, t?.status, setTasks]);

  if (!t) {
    return (
      <main className="page">
        <p className="muted">That task doesn’t exist any more.</p>
        <Link to="/tasks" className="btn quiet" style={{ marginTop: 16 }}>All tasks</Link>
      </main>
    );
  }

  const patch = (o: Partial<Task>) => setTasks((all) => all.map((x) => (x.id === t.id ? { ...x, ...o } : x)));
  const used = usedTokens(t);
  const top = Math.max(1, ...t.steps.map((s) => s.tokens));
  const skill = skills.find((k) => k.from === t.id);
  const saved = Math.max(0, t.usual - used);

  return (
    <main className="page" style={{ maxWidth: 1120, margin: "0 auto" }}>
      <Link to="/tasks" className="btn quiet" style={{ marginBottom: 22 }}>All tasks</Link>
      <div className="between">
        <h1 style={{ fontSize: "clamp(34px, 4.4vw, 54px)", maxWidth: 820 }}>{t.title}</h1>
        <Chip tone={t.status}>{STATUS_LABEL[t.status]}</Chip>
      </div>
      <p className="muted" style={{ marginTop: 10 }}>{t.when}</p>
      <PreviewNote what="This task" />

      <div className="row mt">
        <div style={{ flex: "1.5 1 480px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
          {t.status === "wait" && t.ask && (
            <section className="card alert page">
              <h2>{t.ask.title}</h2>
              {t.ask.kind === "mail" ? (
                <>
                  <label className="lbl" htmlFor="mail" style={{ marginTop: 14 }}>Your reply. Change anything before it goes.</label>
                  <textarea id="mail" className="field" rows={7} value={mail} onChange={(e) => setMail(e.target.value)} />
                </>
              ) : (
                <p style={{ margin: "6px 0 0" }}>{t.ask.text}</p>
              )}
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 16 }}>
                <button className="btn go" onClick={() => patch({ status: "done", at: t.steps.length, result: t.ask?.kind === "mail" ? "Sent to Arjun." : "Added to your calendar and invited Nisha." })}>
                  {t.ask.yes}
                </button>
                <button className="btn quiet" onClick={() => patch({ status: "done", result: t.ask?.kind === "mail" ? "Saved as a draft in Gmail. Nothing was sent." : "Skipped. Nothing was added." })}>
                  {t.ask.kind === "mail" ? "Keep as draft" : "Not now"}
                </button>
              </div>
            </section>
          )}
          {t.status === "fail" && (
            <section className="card" style={{ background: "#141d38", color: "#fff" }}>
              <h2>I stopped</h2>
              <p style={{ margin: "6px 0 16px" }}>{t.why}</p>
              <button className="btn white" onClick={() => patch({ status: "run", why: undefined })}>Try again</button>
            </section>
          )}
          {t.status === "done" && t.result && (
            <section className="card page" style={{ background: "var(--green-soft)", boxShadow: "none" }}>
              <h2>Done</h2>
              <p style={{ marginTop: 6 }}>{t.result}</p>
            </section>
          )}

          <section className="card">
            <h2 style={{ marginBottom: 10 }}>Steps</h2>
            <ol className="steps">
              {t.steps.map((s, i) => {
                const cls = i < t.at ? "ok" : i === t.at && t.status === "run" ? "now" : i === t.at && t.status === "fail" ? "bad" : "";
                return (
                  <li key={s.name} className={cls}>
                    <span className="dot" aria-hidden="true">
                      {cls === "ok" && (
                        <svg width="16" height="16" viewBox="0 0 16 16"><path d="M3 8.5 6.5 12 13 4.5" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
                      )}
                    </span>
                    <span style={{ flex: 1 }}>{s.name}</span>
                    <span className="muted small">
                      {i < t.at ? s.model : i === t.at ? (t.status === "wait" ? "Waiting for you" : t.status === "fail" ? "Stopped here" : "Working") : ""}
                    </span>
                  </li>
                );
              })}
            </ol>
          </section>
        </div>

        <aside style={{ flex: "1 1 320px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
          <section className="card">
            <h2>Tokens</h2>
            <p style={{ fontFamily: "var(--display)", fontSize: 40, fontWeight: 600, margin: "8px 0 2px" }}>{num(used)}</p>
            <p className="muted small" style={{ marginBottom: 14 }}>
              A single big model would use about {num(t.usual)}{saved ? `, so ${num(saved)} saved so far` : ""}.
            </p>
            {t.steps.map((s, i) => (
              <div key={s.name} style={{ padding: "6px 0" }}>
                <div className="between small" style={{ alignItems: "baseline" }}>
                  <span>{s.name}</span>
                  <span className="muted">{i < t.at ? (s.tokens ? num(s.tokens) : "Free") : "Not yet"}</span>
                </div>
                <Bar value={i < t.at ? s.tokens : 0} max={top} />
              </div>
            ))}
          </section>
          <section className="card">
            <h2 style={{ marginBottom: 8 }}>What I looked at</h2>
            {t.sources.map((s) => (
              <p key={s} className="small" style={{ padding: "6px 0 6px 12px", borderLeft: "3px solid #cfd8ee", marginBottom: 6 }}>{s}</p>
            ))}
            {t.file && <Link to="/files" className="link">Open {t.file}</Link>}
          </section>
          {t.status === "done" && (
            <section className="card">
              <h2>Do this again?</h2>
              <p className="muted small" style={{ margin: "6px 0 14px" }}>Saved skills repeat the same steps with far fewer tokens.</p>
              <button
                className={skill ? "btn ink" : "btn go"}
                disabled={!!skill}
                onClick={() => setSkills((k) => [...k, { id: `k${Date.now()}`, name: t.title, steps: t.steps.length, first: used || 1200, again: Math.round((used || 1200) * 0.24), when: "Only when I ask", runs: 0, from: t.id }])}
              >
                {skill ? "Saved as a skill" : "Save as a skill"}
              </button>
            </section>
          )}
        </aside>
      </div>
    </main>
  );
}
