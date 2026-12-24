import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import TaskAsk from "../components/TaskAsk";
import { Chip, ErrorNote, Loading, Toast } from "../components/ui";
import { clearLogins, controlBrowser, fetchBrowser, openBrowser, UnauthorizedError, type BrowserStatus } from "../lib/api";
import { useAuth } from "../lib/auth";
import { time } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";

/** The provider's live view. The address is a key to the browser, so it is never shown or stored. */
function liveView(url: string, held: boolean): string {
  const view = new URL(url);
  view.searchParams.set("interactive", String(held));
  if (held) view.searchParams.set("hideInteractionDialog", "true");
  return view.toString();
}

function Screen({ session }: { session: NonNullable<BrowserStatus["session"]> }) {
  // Keep the first address for this browser: a new one would reload the picture on every refresh.
  const [first, setFirst] = useState({ id: "", url: "" });
  if (session.view_url && first.id !== session.id) setFirst({ id: session.id, url: session.view_url });
  if (session.view_url) {
    return (
      <iframe
        title={session.held ? "The browser. You are in control" : "The browser, live"}
        src={liveView(first.id === session.id ? first.url : session.view_url, session.held)}
        referrerPolicy="no-referrer"
        className="live"
      />
    );
  }
  if (session.screen) return <img src={session.screen} alt="What the browser shows right now" className="live" />;
  return <Loading label="Waiting for the browser’s screen" />;
}

export default function Computer() {
  const { signOut } = useAuth();
  const { data, setData, error, loading, reload } = useLoad(fetchBrowser);
  const [params] = useSearchParams();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const { toast, show } = useToast();
  const open = Boolean(data?.session);

  // Refresh while the page is on screen: often while a browser is open, rarely when not.
  useEffect(() => {
    if (busy) return;
    let stopped = false;
    const t = setInterval(() => {
      if (document.hidden) return;
      fetchBrowser().then((d) => !stopped && setData(d)).catch((e) => {
        if (!stopped && e instanceof UnauthorizedError) signOut();
      });
    }, open ? 3000 : 8000);
    return () => {
      stopped = true;
      clearInterval(t);
    };
  }, [open, busy, setData, signOut]);

  async function act(run: () => Promise<unknown>, done?: string) {
    setBusy(true);
    setActionError("");
    try {
      await run();
      if (done) show(done);
    } catch (e) {
      if (e instanceof UnauthorizedError) return signOut();
      setActionError(e instanceof Error ? e.message : "That didn’t work.");
    } finally {
      await reload();
      setBusy(false);
    }
  }

  function start(e: FormEvent) {
    e.preventDefault();
    void act(async () => {
      await openBrowser(url.trim());
      setUrl("");
    });
  }

  if (!data) {
    return <main className="page">{loading ? <Loading /> : <ErrorNote text={error} retry={reload} />}</main>;
  }

  const { session, task } = data;
  const held = session?.held ?? false;
  const own = session !== null && !session.task_id;
  const ask = task?.pending_action ?? null;
  const [tone, status] = !session
    ? (["done", "Closed"] as const)
    : held
      ? (["wait", "You’re in control"] as const)
      : ask
        ? (["wait", "Waiting for you"] as const)
        : (["run", "Working"] as const);

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1 style={{ fontSize: "clamp(36px, 4.4vw, 56px)" }}>The computer</h1>
          <p className="lead" style={{ marginTop: 10 }}>
            {task ? <>Working on: <Link to={`/tasks/${task.id}`}>{task.title}</Link></> : own ? "Opened by you" : "The browser your bots use for websites."}
          </p>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <Chip tone={tone}>{status}</Chip>
          {session && (
            <button
              className={held ? "btn go" : "btn quiet"}
              disabled={busy}
              onClick={() => void act(() => controlBrowser(!held), own ? "Closed. Your logins are saved." : held ? "Handed back." : undefined)}
            >
              {own ? "I’m done, close it" : held ? "Hand back" : "Take control"}
            </button>
          )}
        </div>
      </div>
      <ErrorNote text={actionError} />

      {!data.set_up ? (
        <section className="card mt"><p>The computer isn’t turned on for this server yet.</p></section>
      ) : !data.allowed ? (
        <section className="card mt">
          <h2>Bots that use websites</h2>
          <p style={{ margin: "6px 0 16px" }}>On the Pro plan, your bots can open websites, press buttons and fill in forms, and you can watch them do it.</p>
          <Link to="/settings/plans" className="btn go">See plans</Link>
        </section>
      ) : (
        <div className="row mt">
          <section className="card" style={{ flex: "2 1 560px", minWidth: 0, padding: session ? 12 : undefined }}>
            {session ? (
              <>
                {held && (
                  <p className="control-note" role="status">
                    You’re in control{own ? "" : " and the bot is paused"}. What you type goes straight to the website, not to the bot.
                    {session.view_url ? " A mouse and keyboard work best; touch may not." : " Use the Chrome window on this machine."}
                  </p>
                )}
                <Screen key={session.id} session={session} />
                <p className="muted small" style={{ margin: "10px 6px 0" }}>Closes by {time(session.ends_by)} at the latest.</p>
              </>
            ) : (
              <>
                <h2>Nothing is open</h2>
                <p className="muted" style={{ margin: "6px 0 16px" }}>
                  It opens by itself when a task needs a website. You can also open a site now and sign in, so your bots can use it later.
                </p>
                <form onSubmit={start}>
                  <label className="lbl" htmlFor="site">Website to sign in to</label>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                    <input id="site" className="field" style={{ flex: "1 1 240px", width: "auto" }} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="example.com" autoFocus={params.has("signin")} autoComplete="off" />
                    <button className="btn go" disabled={busy || url.trim().length < 3}>{busy ? "Opening…" : "Open it"}</button>
                  </div>
                </form>
              </>
            )}
          </section>

          <aside style={{ flex: "1 1 320px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
            {ask && <TaskAsk ask={ask} busy={busy} act={act} onComputer />}
            <section className="card">
              <h2 style={{ marginBottom: 10 }}>{session ? "What it’s doing" : "What it did last"}</h2>
              {data.log.length === 0 && <p className="muted">Nothing yet.</p>}
              {data.log.map((line, i) => (
                <div key={line.at + i} style={{ display: "grid", gridTemplateColumns: "76px minmax(0, 1fr)", gap: 10, padding: "8px 0" }}>
                  <span className="muted small">{time(line.at)}</span>
                  <span style={{ overflowWrap: "anywhere" }}>{line.text}</span>
                </div>
              ))}
            </section>
            <section className="card">
              <h2>Saved logins</h2>
              <p className="muted" style={{ margin: "6px 0 14px" }}>
                {data.saved_logins
                  ? "Sites you signed in to here stay signed in, for all your bots and nobody else. Your passwords aren’t shown to them."
                  : "When you sign in to a site here, it stays signed in for all your bots and nobody else."}
              </p>
              {data.saved_logins && !confirm && (
                <button className="btn quiet" disabled={busy || open} onClick={() => setConfirm(true)}>Clear all logins</button>
              )}
              {data.saved_logins && confirm && (
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <button className="btn danger" disabled={busy || open} onClick={() => void act(clearLogins, "Logins cleared.").then(() => setConfirm(false))}>
                    {busy ? "Clearing…" : "Sign out everywhere"}
                  </button>
                  <button className="btn quiet" onClick={() => setConfirm(false)}>Keep them</button>
                </div>
              )}
              {data.saved_logins && open && <p className="muted small" style={{ marginTop: 10 }}>You can clear them once the browser is closed.</p>}
            </section>
            {data.limit_minutes != null && (
              <p className="muted small">{data.used_minutes} of {data.limit_minutes} browser minutes used this month. Time in control counts too.</p>
            )}
          </aside>
        </div>
      )}
      <Toast text={toast} />
    </main>
  );
}
