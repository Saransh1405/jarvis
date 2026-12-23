import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { deleteMemory, exportMemories, fetchBots, fetchMemories, forgetAllMemories, updateMemory, type MemoryItem } from "../lib/api";
import { when } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";
import { ErrorNote, Loading, Toast } from "../components/ui";

const KINDS = [
  ["", "All"],
  ["person", "People"],
  ["preference", "Preferences"],
  ["goal", "Goals"],
  ["fact", "Facts"],
  ["episode", "Things that happened"],
] as const;

export default function Memory() {
  const [kind, setKind] = useState("");
  const [params, setParams] = useSearchParams();
  const botId = params.get("bot") ?? "";
  const { data: bots } = useLoad(() => fetchBots().catch(() => [])); // only for the picker
  const other = bots?.find((b) => b.id === botId && !b.is_main);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const { toast, show } = useToast();
  const { data, setData, error, loading, reload } = useLoad(() => fetchMemories(kind, query, botId), [kind, query, botId]);

  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);

  async function save() {
    if (!editing || !editing.text.trim()) return;
    try {
      const item = await updateMemory(editing.id, editing.text.trim());
      setData((d) => d?.map((m) => (m.id === item.id ? item : m)) ?? null);
      setEditing(null);
      show("Saved.");
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t save that.");
    }
  }

  async function forget(m: MemoryItem) {
    setData((d) => d?.filter((x) => x.id !== m.id) ?? null);
    try {
      await deleteMemory(m.id);
      show("Forgotten.");
    } catch (e) {
      setData((d) => (d ? [m, ...d] : [m]));
      show(e instanceof Error ? e.message : "Couldn’t forget that.");
    }
  }

  async function forgetEverything() {
    try {
      const n = await forgetAllMemories(botId);
      setConfirmAll(false);
      setData([]);
      show(`Forgot ${n} thing${n === 1 ? "" : "s"}.`);
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t forget everything.");
    }
  }

  async function download() {
    try {
      const body = await exportMemories();
      const url = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: "jarvis-memory.json" });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t export.");
    }
  }

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>What {other ? other.name : "I"} remember{other ? "s" : ""}</h1>
          <p className="lead">Each bot saves useful things from its own chats so you don’t have to repeat yourself. Change or remove anything.</p>
        </div>
        <button className="btn quiet" onClick={download}>Download a copy</button>
      </div>

      <div className="mt" style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
        <div className="seg" role="group" aria-label="Kind">
          {KINDS.map(([k, label]) => (
            <button key={k} aria-pressed={kind === k} onClick={() => setKind(k)}>
              {label}
            </button>
          ))}
        </div>
        {bots && bots.length > 1 && (
          <select className="field" style={{ width: "auto", borderRadius: 25 }} aria-label="Whose memory" value={other?.id ?? bots[0]!.id} onChange={(e) => { setConfirmAll(false); setParams(e.target.value === bots[0]!.id ? {} : { bot: e.target.value }); }}>
            {bots.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        )}
        <input className="field" style={{ maxWidth: 360, borderRadius: 25 }} aria-label="Search memory" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>

      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />

      {data && (
        <section className="card mt">
          {data.length === 0 && (
            <p className="muted">
              {query || kind ? "Nothing matches that." : "Nothing saved yet. Tell me something like “remember that I’m vegetarian”."}
            </p>
          )}
          {data.map((m) => (
            <div key={m.id} className="list-row" style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
              {editing?.id === m.id ? (
                <form
                  style={{ flex: 1, display: "flex", gap: 10, flexWrap: "wrap" }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    void save();
                  }}
                >
                  <input className="field" style={{ flex: "1 1 260px" }} aria-label="Edit memory" maxLength={500} value={editing.text} onChange={(e) => setEditing({ id: m.id, text: e.target.value })} autoFocus />
                  <button className="btn go" type="submit">Save</button>
                  <button className="btn quiet" type="button" onClick={() => setEditing(null)}>Cancel</button>
                </form>
              ) : (
                <>
                  <div style={{ flex: "1 1 280px", minWidth: 0 }}>
                    <p style={{ overflowWrap: "anywhere" }}>{m.content}</p>
                    <span className="muted small">
                      {KINDS.find(([k]) => k === m.kind)?.[1] ?? m.kind} · {m.source === "chat" ? "from a chat" : m.source} · {when(m.updated_at ?? m.created_at)}
                    </span>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button className="btn quiet" onClick={() => setEditing({ id: m.id, text: m.content })}>Edit</button>
                    <button className="btn quiet" onClick={() => void forget(m)}>Forget</button>
                  </div>
                </>
              )}
            </div>
          ))}
        </section>
      )}

      <section className="card mt" style={{ background: "transparent", boxShadow: "none", border: "1px solid var(--line-strong)" }}>
        <h2>Start fresh</h2>
        <p className="muted" style={{ margin: "6px 0 14px" }}>{other ? `Forget everything ${other.name} has saved about you. Your other bots keep theirs.` : "Forget everything saved about you, by me and by your other bots."} This can’t be undone.</p>
        {!confirmAll ? (
          <button className="btn quiet" onClick={() => setConfirmAll(true)}>Forget everything</button>
        ) : (
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button className="btn danger" onClick={() => void forgetEverything()}>Yes, forget everything</button>
            <button className="btn quiet" onClick={() => setConfirmAll(false)}>Keep it</button>
          </div>
        )}
      </section>
      <Toast text={toast} />
    </main>
  );
}
