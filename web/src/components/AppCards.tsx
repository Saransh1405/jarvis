import { useState } from "react";
import { disconnectApp, fetchApps, rememberApp, startApp, type AppStatus } from "../lib/api";
import { useLoad } from "../lib/hooks";
import { ErrorNote, Loading } from "./ui";

type Props = { app: AppStatus; show: (text: string) => void; reload: () => Promise<void> | void };

function AppCard({ app, show, reload }: Props) {
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const expired = app.status === "expired";

  async function connect() {
    setBusy(true);
    try {
      rememberApp(app.name);
      window.location.assign((await startApp(app.id)).url);
    } catch (e) {
      show(e instanceof Error ? e.message : `Couldn’t start connecting ${app.name}.`);
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    try {
      const { revoked } = await disconnectApp(app.id);
      setConfirm(false);
      show(revoked ? `${app.name} disconnected.` : `Disconnected here. Also remove Jarvis in your ${app.name} settings.`);
      await reload();
    } catch (e) {
      show(e instanceof Error ? e.message : `Couldn’t disconnect ${app.name}.`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="between" style={{ alignItems: "center" }}>
        <h2>{app.name}</h2>
        <span className={`chip ${expired ? "fail" : app.status ? "done" : "wait"}`}>
          {expired ? "Needs reconnecting" : app.status ? "Connected" : "Not connected"}
        </span>
      </div>
      <p className="muted">{app.about}.</p>
      {!app.status && (
        <ul className="muted small" style={{ margin: 0, paddingLeft: 18 }}>
          {app.can.map((x) => <li key={x}>{x}</li>)}
          {app.wont.map((x) => <li key={x}>It won’t: {x.charAt(0).toLowerCase() + x.slice(1)}</li>)}
        </ul>
      )}
      {app.account && <p className="muted">{expired ? `Access to ${app.account} has ended.` : `Signed in as ${app.account}.`}</p>}
      {!app.configured && <p className="muted">{app.name} isn’t set up on this server yet.</p>}
      {app.configured && (!app.status || expired) && (
        <button className="btn go" disabled={busy} onClick={() => void connect()} style={{ alignSelf: "flex-start" }}>
          {expired ? "Reconnect" : `Connect ${app.name}`}
        </button>
      )}
      {app.status === "active" && app.manage_url && (
        <p className="small">
          <a href={app.manage_url} target="_blank" rel="noopener noreferrer">{app.manage_label}</a> on {app.name}, to pick what Jarvis sees.
        </p>
      )}
      {app.status && !confirm && (
        <button className="btn quiet" onClick={() => setConfirm(true)} style={{ alignSelf: "flex-start" }}>Disconnect</button>
      )}
      {app.status && confirm && (
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <button className="btn danger" disabled={busy} onClick={() => void disconnect()}>Disconnect {app.name}</button>
          <button className="btn quiet" onClick={() => setConfirm(false)}>Keep it</button>
        </div>
      )}
    </section>
  );
}

/** One card for each app in python/jarvis_ai/apps/catalog.py. */
export default function AppCards({ show }: { show: (text: string) => void }) {
  const { data, error, loading, reload } = useLoad(fetchApps);
  return (
    <>
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />
      {data?.map((app) => <AppCard key={app.id} app={app} show={show} reload={reload} />)}
    </>
  );
}
