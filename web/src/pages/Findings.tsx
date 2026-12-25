import { Link, useSearchParams } from "react-router-dom";
import { ErrorNote, Loading, Toast } from "../components/ui";
import { deleteFinding, fetchBots, fetchFindings, type Finding } from "../lib/api";
import { when } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";

export default function Findings() {
  const [params, setParams] = useSearchParams();
  const botId = params.get("bot") ?? "";
  const { data: bots } = useLoad(() => fetchBots().catch(() => [])); // only for the picker
  const bot = bots?.find((b) => (botId ? b.id === botId : b.is_main));
  const { data, setData, error, loading, reload } = useLoad(() => fetchFindings(botId), [botId]);
  const { toast, show } = useToast();

  async function remove(f: Finding) {
    try {
      await deleteFinding(f.id);
      setData((d) => d && { ...d, findings: d.findings.filter((x) => x.id !== f.id) });
      show("Removed. It may tell you about this again.");
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t remove that.");
    }
  }

  return (
    <main className="page">
      <h1>What {bot && !bot.is_main ? bot.name : "I"} found</h1>
      <p className="lead">Reports from open-ended work, and what was already told to you, so the next report starts with what’s new.</p>
      {bots && bots.length > 1 && (
        <select className="field mt" style={{ width: "auto", maxWidth: "100%", borderRadius: 25 }} aria-label="Which bot" value={bot?.id ?? ""} onChange={(e) => setParams(e.target.value === bots[0]!.id ? {} : { bot: e.target.value })}>
          {bots.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
      )}
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />
      {data && data.reports.length + data.findings.length === 0 && (
        <section className="card mt">
          <h2>Nothing yet</h2>
          <p className="muted" style={{ margin: "6px 0 14px" }}>Ask for something that needs looking into, like “find what my competitors launched this week”.</p>
          <Link to={`/tasks${botId ? `?bot=${encodeURIComponent(botId)}` : ""}`} className="btn go">Give it a task</Link>
        </section>
      )}
      {data && data.reports.length + data.findings.length > 0 && (
        <div className="row mt">
          <section className="card" style={{ flex: "1 1 320px", minWidth: 0 }}>
            <h2 style={{ marginBottom: 8 }}>Reports</h2>
            {data.reports.length === 0 && <p className="muted">No reports yet.</p>}
            {data.reports.map((r) => (
              <p key={r.task_id} style={{ padding: "10px 0", borderBottom: "1px solid var(--line)", overflowWrap: "anywhere" }}>
                <Link to={`/tasks/${r.task_id}`} className="link">{r.title}</Link>
                <span className="muted small" style={{ display: "block" }}>{r.finished_at && when(r.finished_at)}{r.routine && ", on schedule"}</span>
              </p>
            ))}
          </section>
          <section className="card" style={{ flex: "1.5 1 420px", minWidth: 0 }}>
            <h2 style={{ marginBottom: 8 }}>Already told you</h2>
            {data.findings.length === 0 && <p className="muted">Nothing remembered.</p>}
            {data.findings.map((f) => (
              <div key={f.id} className="between" style={{ padding: "10px 0", borderBottom: "1px solid var(--line)", gap: 12, flexWrap: "nowrap", alignItems: "flex-start" }}>
                <p style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  {f.text}
                  <span className="muted small" style={{ display: "block" }}>
                    <Link to={`/tasks/${f.task_id}`}>{when(f.created_at)}</Link>
                    {/^https?:/.test(f.url) && <> · <a href={f.url} target="_blank" rel="noopener noreferrer">{new URL(f.url).hostname.replace(/^www\./, "")}</a></>}
                  </span>
                </p>
                <button className="btn quiet" style={{ flex: "none" }} aria-label={`Remove: ${f.text}`} onClick={() => void remove(f)}>Remove</button>
              </div>
            ))}
          </section>
        </div>
      )}
      <Toast text={toast} />
    </main>
  );
}
