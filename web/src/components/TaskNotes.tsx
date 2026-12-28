import { useState, type FormEvent } from "react";
import { addTaskNote, type TaskItem } from "../lib/api";

/** Change or add something while the task is going. */
export default function TaskNotes({ task: t, onChange, onProblem }: { task: TaskItem; onChange: (t: TaskItem) => void; onProblem: (e: unknown) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const going = t.status !== "done" && t.status !== "failed" && t.status !== "cancelled";
  const notes = t.notes ?? [];
  if (!going && !notes.length) return null;

  async function send(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      onChange(await addTaskNote(t.id, text.trim()));
      setText("");
    } catch (err) {
      onProblem(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h2>{going ? "Change or add something" : "What you added"}</h2>
      {notes.length > 0 && (
        <ul style={{ margin: "10px 0 0", paddingLeft: 20 }}>
          {notes.map((n, i) => <li key={i} style={{ marginBottom: 4, overflowWrap: "anywhere" }}>{n.text}{going && !n.read && <span className="muted small"> · not read yet</span>}</li>)}
        </ul>
      )}
      {going && (
        <form onSubmit={send} style={{ marginTop: 12, display: "grid", gap: 10, justifyItems: "start" }}>
          <textarea className="field" aria-label="What to change or add" rows={2} maxLength={1000} disabled={busy} placeholder="Make it shorter, and leave out the prices" value={text} onChange={(e) => setText(e.target.value)} />
          <button className="btn quiet" type="submit" disabled={busy || !text.trim()}>Tell Jarvis</button>
          <p className="muted small">
            {t.status === "waiting" ? "I read this after you answer above." : t.status === "watching" ? "I read this when the reply comes." : "I read this before my next step."} What’s already sent or booked stays that way.
          </p>
        </form>
      )}
    </section>
  );
}
