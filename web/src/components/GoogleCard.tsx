import { useState } from "react";
import { disconnectGoogle, fetchGoogle, startGoogle, type GoogleService } from "../lib/api";
import { useLoad } from "../lib/hooks";
import { ErrorNote, Loading } from "./ui";

const SERVICES: [GoogleService, string, string][] = [
  ["calendar", "Google Calendar", "See your events and add new ones you approve."],
  ["gmail", "Gmail", "Search and read your mail, and send emails you approve."],
];

export default function GoogleCard({ show }: { show: (text: string) => void }) {
  const { data, error, loading, reload } = useLoad(fetchGoogle);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const expired = data?.status === "expired";

  async function connect(service: GoogleService) {
    setBusy(true);
    try {
      window.location.assign((await startGoogle(service)).url);
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t start connecting Google.");
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    try {
      const { revoked } = await disconnectGoogle();
      setConfirm(false);
      show(revoked ? "Google disconnected." : "Disconnected here. Also remove Jarvis in your Google Account settings.");
      await reload();
    } catch (e) {
      show(e instanceof Error ? e.message : "Couldn’t disconnect Google.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="between" style={{ alignItems: "center" }}>
        <h2>Google</h2>
        {data && (
          <span className={`chip ${expired ? "fail" : data.status ? "done" : "wait"}`}>
            {expired ? "Needs reconnecting" : data.status ? "Connected" : "Not connected"}
          </span>
        )}
      </div>
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />
      {data?.email && <p className="muted">{expired ? `Access to ${data.email} has ended.` : `Signed in as ${data.email}.`}</p>}
      {data && !data.configured && <p className="muted">Google isn’t set up on this server yet. The steps are in docs/Google_Setup.md.</p>}
      {data?.configured &&
        SERVICES.map(([key, name, text]) => {
          const on = data[key] && !expired;
          return (
            <div key={key} className="list-row" style={{ flexWrap: "wrap" }}>
              <div style={{ flex: "1 1 200px" }}>
                <strong style={{ fontWeight: 600 }}>{name}</strong>
                <span className="muted small" style={{ display: "block" }}>
                  {on && key === "gmail" && !data.gmail_send ? "I can read your mail but not send. Reconnect to allow sending." : text}
                </span>
              </div>
              {on && (key !== "gmail" || data.gmail_send) ? (
                <span className="chip done">On</span>
              ) : (
                <button className="btn go" disabled={busy} aria-label={`Connect ${name}`} onClick={() => void connect(key)}>
                  {data[key] ? "Reconnect" : "Connect"}
                </button>
              )}
            </div>
          );
        })}
      {data?.status && !confirm && (
        <button className="btn quiet" onClick={() => setConfirm(true)} style={{ alignSelf: "flex-start" }}>Disconnect</button>
      )}
      {data?.status && confirm && (
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <button className="btn danger" disabled={busy} onClick={() => void disconnect()}>Disconnect Calendar and Gmail</button>
          <button className="btn quiet" onClick={() => setConfirm(false)}>Keep it</button>
        </div>
      )}
    </section>
  );
}
