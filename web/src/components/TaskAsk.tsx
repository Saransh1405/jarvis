import { Link } from "react-router-dom";
import { approveAction, canAlwaysAllow, HAND_OVER, REPLY, rejectAction, toolLabel, type TaskItem } from "../lib/api";
import { describeArgs } from "../lib/format";

/** What a waiting task needs from the user: a yes or no, or their turn in the browser. */
export default function TaskAsk({ ask, busy, act, onComputer = false }: {
  ask: NonNullable<TaskItem["pending_action"]>;
  busy: boolean;
  act: (run: () => Promise<unknown>, done?: string) => void;
  onComputer?: boolean;
}) {
  const yourTurn = ask.tool_name === HAND_OVER;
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
      <h2>{yourTurn ? "Your turn on the website" : `${toolLabel(ask.tool_name)}?`}</h2>
      <p style={{ margin: "6px 0 0", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        {yourTurn ? String(ask.arguments.bot_says || "Do your part on the page, then hand it back.") : describeArgs(ask.arguments)}
      </p>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 16 }}>
        {!yourTurn && (
          <button className="btn go" disabled={busy} onClick={() => act(() => approveAction(ask.action_id), "Approved. Carrying on.")}>
            Yes, go ahead
          </button>
        )}
        {yourTurn && !onComputer && <Link to="/computer" className="btn go">Open the computer</Link>}
        {canAlwaysAllow(ask.tool_name) && (
          <button className="btn quiet" disabled={busy} onClick={() => act(() => approveAction(ask.action_id, true), "Approved. I won’t ask about this again.")}>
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
