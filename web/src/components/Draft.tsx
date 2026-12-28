import type { Edits, PendingAction } from "../lib/api";
import { describeArgs } from "../lib/format";

type Asked = Pick<PendingAction, "arguments" | "editable">;
/** Start rewriting: every text that may change, as it is now. */
export const startEdits = (ask: Asked): Edits => Object.fromEntries((ask.editable ?? []).map((k) => [k, String(ask.arguments[k])]));
const name = (key: string) => key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, " ");

/** Everything a yes will do. With edits, its texts can be rewritten first; the rest stays as it is. */
export default function Draft({ ask, edits, onEdit, className = "" }: { ask: Asked; edits: Edits | null; onEdit: (e: Edits) => void; className?: string }) {
  const rest = edits ? Object.fromEntries(Object.entries(ask.arguments).filter(([k]) => !(k in edits))) : ask.arguments;
  return (
    <>
      {(!edits || Object.keys(rest).length > 0) && <p className={className} style={{ margin: "6px 0 0", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{describeArgs(rest)}</p>}
      {edits && Object.entries(edits).map(([k, v]) => (
        <label key={k} style={{ display: "block", marginTop: 12 }}>
          <span className="lbl">{name(k)}</span>
          {k === "subject" || k === "title"
            ? <input className="field" value={v} onChange={(e) => onEdit({ ...edits, [k]: e.target.value })} />
            : <textarea className="field" rows={8} maxLength={20000} value={v} onChange={(e) => onEdit({ ...edits, [k]: e.target.value })} />}
        </label>
      ))}
    </>
  );
}
