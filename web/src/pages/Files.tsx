import { useState } from "react";
import { Link } from "react-router-dom";
import YourFiles from "../components/YourFiles";
import { PreviewNote } from "../components/ui";
import { FILES } from "../lib/preview";

export default function Files() {
  const [pick, setPick] = useState(0);
  const [sent, setSent] = useState<Record<number, boolean>>({});
  const f = FILES[pick];
  return (
    <main className="page">
      <h1>Files</h1>
      <p className="lead">What you attached in chats, and what I made for you.</p>
      <YourFiles />
      <PreviewNote what="Everything below" />
      <div className="row mt">
        <section className="card" style={{ flex: "1 1 280px", padding: 14 }}>
          {FILES.map((x, i) => (
            <button
              key={x.name}
              aria-pressed={i === pick}
              onClick={() => setPick(i)}
              style={{ width: "100%", textAlign: "left", padding: "12px 14px", border: 0, borderRadius: 14, background: i === pick ? "var(--blue-soft)" : "transparent", display: "flex", justifyContent: "space-between", gap: 10 }}
            >
              <strong style={{ fontWeight: 600 }}>{x.name}</strong>
              <span className="muted small">{x.kind}</span>
            </button>
          ))}
        </section>
        <section className="card page" key={f.name} style={{ flex: "2.2 1 480px" }}>
          <div className="between" style={{ alignItems: "center" }}>
            <h2>{f.name}</h2>
            <button className={sent[pick] ? "btn ink" : "btn quiet"} disabled={sent[pick]} onClick={() => setSent({ ...sent, [pick]: true })}>
              {sent[pick] ? "Sent to Telegram" : "Send to Telegram"}
            </button>
          </div>
          <div style={{ marginTop: 16, padding: 20, borderRadius: 16, background: "#f4f6fb", fontFamily: f.kind === "Table" ? "ui-monospace, Menlo, monospace" : undefined, fontSize: f.kind === "Table" ? 15 : undefined }}>
            {f.lines.map((l) => <p key={l} style={{ padding: "4px 0" }}>{l}</p>)}
          </div>
          <Link to={`/tasks/${f.from}`} className="link" style={{ display: "inline-block", marginTop: 14, lineHeight: "44px" }}>See the task that made this</Link>
        </section>
      </div>
    </main>
  );
}
