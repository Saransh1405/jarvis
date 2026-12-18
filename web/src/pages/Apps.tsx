import { useState } from "react";
import { Link } from "react-router-dom";
import { fetchTelegram, linkTelegram, unlinkTelegram } from "../lib/api";
import { useLoad, useToast } from "../lib/hooks";
import { ErrorNote, Loading, PreviewNote, Toast } from "../components/ui";

const SOON = [
  ["Gmail", "Read and sum up your mail, draft replies you approve."],
  ["Google Calendar", "See your day, find free time, add events you approve."],
];
const CHANNELS: [string, string, string][] = [
  ["slack", "Slack", "Following #launch and #ops"],
  ["teams", "Microsoft Teams", "Added to Product team"],
  ["calls", "Video calls", "Joins calls you invite it to and takes notes"],
];
const TOOLS: [string, string][] = [["read_notes", "Always allowed"], ["create_ticket", "Ask me first"], ["delete_record", "Never"]];

export default function Apps() {
  const { data, setData, error, loading, reload } = useLoad(fetchTelegram);
  const [link, setLink] = useState("");
  const [confirm, setConfirm] = useState(false);
  const { toast, show } = useToast();
  const [chan, setChan] = useState<Record<string, boolean>>({ slack: true });
  const [sites, setSites] = useState([["trains.example.in", "Signed in 2 days ago"], ["Company expenses portal", "Signed in last week"], ["Electricity board", "Signed in today"]]);
  const [rules, setRules] = useState<Record<string, string>>(Object.fromEntries(TOOLS));

  async function start() {
    try {
      const r = await linkTelegram();
      setLink(r.url);
      window.open(r.url, "_blank", "noopener");
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t start linking.");
    }
  }

  async function disconnect() {
    try {
      await unlinkTelegram();
      setData({ linked: false, status: null, username: null });
      setConfirm(false);
      show("Telegram disconnected.");
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t disconnect.");
    }
  }

  return (
    <main className="page">
      <h1>Apps</h1>
      <p className="lead">Where I can reach you and what I can work with.</p>
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />

      <div className="grid mt">
        {data && (
          <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="between" style={{ alignItems: "center" }}>
              <h2>Telegram</h2>
              <span className={`chip ${data.linked ? "done" : "wait"}`}>{data.linked ? "Linked" : "Not linked"}</span>
            </div>
            <p className="muted">
              {data.linked
                ? `Reminders, your morning brief and approvals come to ${data.username ? "@" + data.username : "your Telegram"}.`
                : "Get reminders and approve actions from your phone."}
            </p>
            {!data.linked && (
              <>
                <button className="btn go" onClick={() => void start()} style={{ alignSelf: "flex-start" }}>
                  Link Telegram
                </button>
                {link && (
                  <p className="small">
                    Opened Telegram. Press Start there, then{" "}
                    <button className="link" onClick={() => void reload()}>check again</button>. If nothing opened,{" "}
                    <a href={link} target="_blank" rel="noopener noreferrer">open the link</a>.
                  </p>
                )}
              </>
            )}
            {data.linked && !confirm && (
              <button className="btn quiet" onClick={() => setConfirm(true)} style={{ alignSelf: "flex-start" }}>Disconnect</button>
            )}
            {data.linked && confirm && (
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                <button className="btn danger" onClick={() => void disconnect()}>Disconnect Telegram</button>
                <button className="btn quiet" onClick={() => setConfirm(false)}>Keep it</button>
              </div>
            )}
          </section>
        )}
        {SOON.map(([name, text]) => (
          <section key={name} className="card" style={{ display: "flex", flexDirection: "column", gap: 12, opacity: 0.85 }}>
            <div className="between" style={{ alignItems: "center" }}>
              <h2>{name}</h2>
              <span className="chip run">Coming soon</span>
            </div>
            <p className="muted">{text}</p>
          </section>
        ))}
      </div>

      <h2 style={{ marginTop: 48 }}>Coming next</h2>
      <PreviewNote what="This section" />
      <section className="card mt">
        <h2 style={{ marginBottom: 6 }}>Work chat and calls</h2>
        <p className="muted" style={{ marginBottom: 14 }}>Add a bot to a channel and it follows the conversation, answers questions and offers to take work.</p>
        {CHANNELS.map(([k, name, text]) => (
          <div key={k} className="list-row" style={{ flexWrap: "wrap" }}>
            <div style={{ flex: "1 1 240px" }}>
              <strong style={{ fontWeight: 600 }}>{name}</strong>
              <span className="muted small" style={{ display: "block" }}>{chan[k] ? text : "Not added yet"}</span>
            </div>
            <button className={chan[k] ? "btn quiet" : "btn go"} onClick={() => setChan({ ...chan, [k]: !chan[k] })}>{chan[k] ? "Remove" : "Add"}</button>
          </div>
        ))}
      </section>
      <div className="row mt">
        <section className="card" style={{ flex: "1 1 380px" }}>
          <h2 style={{ marginBottom: 6 }}>Sites I’m signed in to</h2>
          <p className="muted" style={{ marginBottom: 12 }}>For sites with no app to connect, I use my own browser. You sign in yourself, and I never see your password.</p>
          {sites.map(([n, w]) => (
            <div key={n} className="list-row">
              <span style={{ flex: 1 }}>
                <strong style={{ display: "block", fontWeight: 600 }}>{n}</strong>
                <span className="muted small">{w}</span>
              </span>
              <button className="btn quiet" onClick={() => setSites(sites.filter((x) => x[0] !== n))}>Sign out</button>
            </div>
          ))}
          <Link to="/bots/jarvis/computer" className="btn ink" style={{ marginTop: 14 }}>Sign in to a new site</Link>
        </section>
        <section className="card" style={{ flex: "1.3 1 440px", overflowX: "auto" }}>
          <h2 style={{ marginBottom: 6 }}>Your own tools</h2>
          <p className="muted" style={{ marginBottom: 10 }}>home-lab, an MCP server on your Tailscale network. Choose what I may do with each tool.</p>
          <table className="table">
            <thead><tr><th scope="col">Tool</th><th scope="col">Permission</th></tr></thead>
            <tbody>
              {TOOLS.map(([t]) => (
                <tr key={t}>
                  <th scope="row">{t}</th>
                  <td>
                    <select className="field" aria-label={`Permission for ${t}`} value={rules[t]} onChange={(e) => setRules({ ...rules, [t]: e.target.value })}>
                      <option>Always allowed</option>
                      <option>Ask me first</option>
                      <option>Never</option>
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
      <Toast text={toast} />
    </main>
  );
}
