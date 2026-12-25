import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { fetchConversations, fetchReminders, fetchSettings, fetchTasks, fetchTelegram, fetchUsage, toolLabel, REPLY } from "../lib/api";
import { compact, greeting, inr, when } from "../lib/format";
import { useLoad } from "../lib/hooks";
import { Bar, ErrorNote, Loading } from "../components/ui";

export const DEFAULT_BUDGET = 20000;

const NOTICES = [
  { id: "inbox", title: "412 promotional emails since November", text: "Want me to archive them? Nothing from people you’ve replied to.", yes: "Archive them", done: "Archived 412 emails. You can undo it from Gmail.", bg: "#e9eef8" },
  { id: "contract", title: "Vendor contract due Monday", text: "Nisha mentioned it twice in #launch. Should I draft the renewal email?", yes: "Draft it", done: "Draft saved. I’ll show you before anything is sent.", bg: "#ffe7df" },
];

export default function Home() {
  const navigate = useNavigate();
  const [ask, setAsk] = useState("");
  const [answers, setAnswers] = useState<Record<string, "yes" | "no">>({});
  const notices = NOTICES.filter((n) => answers[n.id] !== "no");
  const { data, error, loading, reload } = useLoad(async () => {
    const [reminders, usage, chats, settings, telegram, waiting] = await Promise.all([
      fetchReminders(),
      fetchUsage(7),
      fetchConversations(),
      fetchSettings(),
      fetchTelegram().catch(() => null),
      fetchTasks("waiting").catch(() => []),
    ]);
    return { reminders, usage, chats, settings, telegram, waiting };
  });
  const waiting = data?.waiting ?? [];

  function go(e: FormEvent) {
    e.preventDefault();
    if (ask.trim()) navigate(`/chat?send=1&q=${encodeURIComponent(ask.trim())}`);
  }

  const budget = Number(data?.settings.feature_flags?.daily_token_budget) || DEFAULT_BUDGET;
  const today = data?.usage.today;
  const usedToday = today ? today.input_tokens + today.output_tokens : 0;
  const pct = Math.round((usedToday / budget) * 100);

  return (
    <main className="page">
      <h1>{greeting()}.</h1>
      <p className="lead">
        {waiting.length
          ? `${waiting.length} thing${waiting.length === 1 ? "" : "s"} need${waiting.length === 1 ? "s" : ""} you. I’ve got the rest.`
          : data && data.reminders.length
            ? `${data.reminders.length} reminder${data.reminders.length === 1 ? "" : "s"} coming up. I’ll nudge you on time.`
            : "Nothing waiting on you. Ask me anything below."}
      </p>

      <form onSubmit={go} className="card" style={{ marginTop: 28, padding: 12, display: "flex", gap: 10, borderRadius: 32 }}>
        <input
          className="field"
          aria-label="Ask Jarvis"
          placeholder="Remind me to call the bank at 4 pm…"
          value={ask}
          onChange={(e) => setAsk(e.target.value)}
          style={{ border: 0, fontSize: 19 }}
        />
        <button className="btn go" type="submit">Ask</button>
      </form>

      {(waiting.length > 0 || notices.length > 0) && (
        <section className="mt">
          <div className="between" style={{ alignItems: "baseline", marginBottom: 12 }}>
            <h2>Needs you, and things I noticed</h2>
            {notices.length > 0 && <span className="preview-note" style={{ margin: 0 }}>“I noticed” is a preview, sample data</span>}
          </div>
          <div className="grid">
            {waiting.map((t) => (
              <Link key={t.id} to={`/tasks/${t.id}`} className="card" style={{ color: "inherit", textDecoration: "none", padding: 22, outline: "3px solid var(--coral)" }}>
                <span className="chip wait">Needs you</span>
                <h3 style={{ marginTop: 10 }}>{t.pending_action?.tool_name === REPLY ? `${t.pending_action.arguments.from} replied` : t.pending_action ? `${toolLabel(t.pending_action.tool_name)}?` : t.title}</h3>
                <p className="muted small">{t.title}</p>
              </Link>
            ))}
            {notices.map((n) => (
              <section key={n.id} className="card page" style={{ padding: 22, background: n.bg, boxShadow: "none", display: "flex", flexDirection: "column", gap: 10 }}>
                <h3>{n.title}</h3>
                <p className="small">{answers[n.id] ? n.done : n.text}</p>
                {!answers[n.id] && (
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: "auto" }}>
                    <button className="btn ink" onClick={() => setAnswers({ ...answers, [n.id]: "yes" })}>{n.yes}</button>
                    <button className="btn quiet" onClick={() => setAnswers({ ...answers, [n.id]: "no" })}>Not now</button>
                  </div>
                )}
              </section>
            ))}
          </div>
        </section>
      )}

      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />

      {data && (
        <div className="row mt">
          <section className="card" style={{ flex: "1.4 1 420px" }}>
            <div className="between" style={{ marginBottom: 8 }}>
              <h2>Coming up</h2>
              <Link to="/chat?q=Remind%20me%20to%20" className="link">Add a reminder</Link>
            </div>
            {data.reminders.length === 0 && <p className="muted">No reminders. Try “remind me to water the plants at 7 pm”.</p>}
            {data.reminders.slice(0, 6).map((r) => (
              <div key={r.id} className="list-row">
                <span style={{ flex: 1, minWidth: 0 }}>{r.message}</span>
                <span className="muted small" style={{ whiteSpace: "nowrap" }}>
                  {when(r.due_at)}
                  {r.recurring ? ", repeats" : ""}
                </span>
              </div>
            ))}
          </section>

          <div style={{ flex: "1 1 320px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
            <Link to="/usage" className="card blue" style={{ textDecoration: "none", color: "#fff" }}>
              <h2>Today</h2>
              <p style={{ fontFamily: "var(--display)", fontSize: 46, lineHeight: 1.05, fontWeight: 600, margin: "14px 0 4px" }}>
                {compact(usedToday)} tokens
              </p>
              <p className="muted" style={{ marginBottom: 12 }}>
                {inr(today?.cost_usd ?? 0)} so far, {pct}% of your daily budget
              </p>
              <Bar value={usedToday} max={budget} color={pct >= 80 ? "#ff7a59" : "#fff"} />
            </Link>

            {data.telegram && !data.telegram.linked && (
              <section className="card" style={{ background: "#ffe7df", boxShadow: "none" }}>
                <h3>Get reminders on your phone</h3>
                <p className="small" style={{ margin: "6px 0 14px" }}>Link Telegram and I’ll message you there.</p>
                <Link to="/apps" className="btn ink">Link Telegram</Link>
              </section>
            )}

            <section className="card">
              <div className="between" style={{ marginBottom: 6 }}>
                <h2>Recent chats</h2>
                <Link to="/chat" className="link">New chat</Link>
              </div>
              {data.chats.length === 0 && <p className="muted">No chats yet.</p>}
              {data.chats.slice(0, 4).map((c) => (
                <Link key={c.id} to={`/chat/${c.id}`} className="list-row" style={{ color: "inherit", textDecoration: "none" }}>
                  <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.title}</span>
                  <span className="muted small" style={{ whiteSpace: "nowrap" }}>{when(c.updatedAt)}</span>
                </Link>
              ))}
            </section>
          </div>
        </div>
      )}
    </main>
  );
}
