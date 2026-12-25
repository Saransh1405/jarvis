import type { ReactNode } from "react";

export function Switch({ on, label, onChange }: { on: boolean; label: string; onChange: (v: boolean) => void }) {
  return <button type="button" className="switch" role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)} />;
}

export function Chip({ tone, children }: { tone: "wait" | "run" | "sleep" | "done" | "fail"; children: ReactNode }) {
  return <span className={`chip ${tone}`}>{children}</span>;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" aria-label={label} style={{ display: "grid", placeItems: "center", padding: 40 }}>
      <div className="spin" />
    </div>
  );
}

export function ErrorNote({ text, retry }: { text: string; retry?: () => void }) {
  if (!text) return null;
  return (
    <div className="card flat" role="alert" style={{ background: "#ffe7df" }}>
      <p>{text}</p>
      {retry && (
        <button className="btn quiet" style={{ marginTop: 12 }} onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Toast({ text }: { text: string }) {
  return text ? (
    <div className="toast" role="status">
      {text}
    </div>
  ) : null;
}

export function Bar({ value, max, color }: { value: number; max: number; color?: string }) {
  const w = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <div className="bar" aria-hidden="true">
      <div style={{ width: `${w}%`, background: color }} />
    </div>
  );
}

const LINK = /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>"')\]]*[^\s<>"')\].,;:!?])/g;

function site(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** Text with its web links clickable. A named link also shows the site it really goes to. */
export function Linked({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  let from = 0;
  for (const m of text.matchAll(LINK)) {
    const url = m[2] ?? m[3]!;
    if (!site(url)) continue;
    parts.push(
      text.slice(from, m.index),
      <a key={m.index} href={url} target="_blank" rel="noopener noreferrer">{m[1] ?? url}</a>,
      m[1] ? ` (${site(url)})` : "",
    );
    from = m.index + m[0].length;
  }
  return <>{parts}{text.slice(from)}</>;
}

/** Marks a screen that runs on sample data until its backend exists. */
export function PreviewNote({ what }: { what: string }) {
  return (
    <p className="preview-note" role="note">
      <strong>Preview.</strong> {what} isn’t connected to the backend yet, so this uses sample data and resets when you reload.
    </p>
  );
}
