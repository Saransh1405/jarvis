import { useState } from "react";
import { Link } from "react-router-dom";
import { approveAction, askTitle, canAlwaysAllow, HAND_OVER, REPLY, rejectAction, type Edits, type TaskItem } from "../lib/api";
import Draft, { startEdits } from "./Draft";

/** What a waiting task needs from the user: a yes or no, or their turn in the browser. */
export default function TaskAsk({ ask, busy, act, onComputer = false }: {
  ask: NonNullable<TaskItem["pending_action"]>;
  busy: boolean;
  act: (run: () => Promise<unknown>, done?: string) => void;
  onComputer?: boolean;
}) {
  const yourTurn = ask.tool_name === HAND_OVER;
  const [draft, setDraft] = useState<{ id: string; edits: Edits } | null>(null);
  const edits = draft?.id === ask.action_id ? draft.edits : null; // the next question starts afresh
  const empty = !!edits && Object.values(edits).some((v) => !v.trim());
  if (ask.tool_name === REPLY) {
    const { from, subject, message } = ask.arguments as Record<string, string>;
    return (
      <section className="card alert page">
        <h2>The reply is here</h2>
        <p style={{ margin: "6px 0 0", overflowWrap: "anywhere" }}><strong>{from}</strong> · {subject}</p>
        <p style={{ margin: "10px 0 0", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{message}</p>
        <button className="btn go" style={{ marginTop: 16 }} disabled={busy} onClick={() => act(() => approveAction(ask.action_id), "Marked as done.")}>
          Mark as done
        </button>
      </section>
    );
  }
  return (
    <section className="card alert page">
      <h2>{yourTurn ? "Your turn on the website" : askTitle(ask)}</h2>
      {ask.reason && <p style={{ margin: "6px 0 0", overflowWrap: "anywhere" }}><strong>Why I’m asking:</strong> {ask.reason}</p>}
      {yourTurn
        ? <p style={{ margin: "6px 0 0", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{String(ask.arguments.bot_says || "Do your part on the page, then hand it back.")}</p>
        : <Draft ask={ask} edits={edits} onEdit={(e) => setDraft({ id: ask.action_id, edits: e })} />}
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 16 }}>
        {!yourTurn && (
          <button className="btn go" disabled={busy || empty} onClick={() => act(() => approveAction(ask.action_id, false, edits ?? {}), "Approved. Carrying on.")}>
            Yes, go ahead
          </button>
        )}
        {yourTurn && !onComputer && <Link to="/computer" className="btn go">Open the computer</Link>}
        {!!ask.editable?.length && (
          <button className="btn quiet" disabled={busy} onClick={() => setDraft(edits ? null : { id: ask.action_id, edits: startEdits(ask) })}>{edits ? "Undo my changes" : "Change the text"}</button>
        )}
        {canAlwaysAllow(ask) && (
          <button className="btn quiet" disabled={busy || empty} onClick={() => act(() => approveAction(ask.action_id, true, edits ?? {}), "Approved. I won’t ask about this again.")}>
            Yes, and don’t ask again
          </button>
        )}
        <button className="btn quiet" disabled={busy} onClick={() => act(() => rejectAction(ask.action_id), yourTurn ? "Task stopped." : "Stopped. Nothing was done.")}>
          {yourTurn ? "Stop the task" : "No"}
        </button>
      </div>
    </section>
  );
}
