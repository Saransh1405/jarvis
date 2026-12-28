import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { acceptSuggestion, dismissSuggestion, PlanLimitError, UnauthorizedError, type Suggestion } from "../lib/api";
import { useAuth } from "../lib/auth";

const LESS: Record<Suggestion["topic"], string> = { email: "about email", calendar: "about your calendar", tasks: "about tasks that failed", routine: "of routines" };

/** Something Jarvis offers to do. It does nothing until the user says yes. */
export default function SuggestionCard({ s, onGone }: { s: Suggestion; onGone: () => void }) {
  const { signOut } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [less, setLess] = useState(false);
  const [problem, setProblem] = useState<{ text: string; plan: boolean } | null>(null);
  const routine = s.topic === "routine";

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await work();
    } catch (e) {
      if (e instanceof UnauthorizedError) signOut();
      else setProblem({ text: e instanceof Error ? e.message : "That didn’t work.", plan: e instanceof PlanLimitError });
    } finally {
      setBusy(false);
    }
  }
  const yes = () => run(async () => {
    const made = await acceptSuggestion(s.id);
    navigate(made.task_id ? `/tasks/${made.task_id}` : "/skills");
  });
  const no = (less: boolean) => run(async () => {
    await dismissSuggestion(s.id, less);
    if (less) setLess(true);
    else onGone();
  });

  return (
    <section className="card page" style={{ padding: 22, background: routine ? "#e9eef8" : "#ffe7df", boxShadow: "none", display: "flex", flexDirection: "column", gap: 10 }}>
      <h3 style={{ overflowWrap: "anywhere" }}>{s.title}</h3>
      {less ? <p className="small" role="status">Okay. No more suggestions {LESS[s.topic]} for a month.</p> : (
        <>
          <p className="small" style={{ overflowWrap: "anywhere" }}>{s.text}</p>
          <p className="small muted" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{routine ? "It would run:" : "I would:"} “{s.request}”</p>
          {problem && <p role="alert" className="error small">{problem.text} {problem.plan && <Link to="/settings/plans">See plans</Link>}</p>}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: "auto" }}>
            <button className="btn ink" disabled={busy} onClick={() => void yes()}>{routine ? "Add routine" : "Yes, do it"}</button>
            <button className="btn quiet" disabled={busy} onClick={() => void no(false)}>Dismiss</button>
            <button className="btn quiet" disabled={busy} onClick={() => void no(true)}>Less of this</button>
          </div>
        </>
      )}
    </section>
  );
}
