import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  PlanLimitError,
  UnauthorizedError,
  actionLabel,
  approveAction,
  fetchConversations,
  fetchMessages,
  rejectAction,
  streamChat,
  withActionId,
  type ChatMessage,
  type Conversation,
  type PendingAction,
} from "../lib/api";
import { Linked } from "../components/ui";
import { useAuth } from "../lib/auth";
import { describeArgs, when } from "../lib/format";

type Line = ChatMessage & { pending?: PendingAction | null };

const STARTERS = ["What’s on my plate today?", "What’s in the news today?", "Remind me to drink water at 3 pm", "Remember that I prefer trains to flights", "What is 18% of 2,450?"];

export default function Chat() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { signOut } = useAuth();
  const [chats, setChats] = useState<Conversation[]>([]);
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState(params.get("q") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [limited, setLimited] = useState(false);
  const [showList, setShowList] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const convId = useRef<string | null>(id ?? null);
  const sentFromHome = useRef(false);
  const createdHere = useRef<string | null>(null);

  const fail = (e: unknown) => {
    if (e instanceof UnauthorizedError) signOut();
    else {
      setLimited(e instanceof PlanLimitError);
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  };

  useEffect(() => {
    fetchConversations().then(setChats).catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const prevId = useRef<string | undefined | null>(null); // null = first run
  useEffect(() => {
    if (prevId.current === id) return;
    const first = prevId.current === null;
    prevId.current = id;
    convId.current = id ?? null;
    setError("");
    if (!id) {
      if (!first) setLines([]);
      return;
    }
    if (id === createdHere.current) return; // we just created this chat; keep the live lines and any approval card
    fetchMessages(id).then(setLines).catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [lines]);

  useEffect(() => {
    if (params.get("send") === "1" && draft.trim() && !sentFromHome.current) {
      sentFromHome.current = true;
      setParams({}, { replace: true });
      void send(draft);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    setDraft("");
    setError("");
    setBusy(true);
    const botId = `b${Date.now()}`;
    setLines((l) => [...l, { id: `u${Date.now()}`, role: "user", content: message }, { id: botId, role: "assistant", content: "" }]);
    try {
      const res = await streamChat(message, convId.current, (t) =>
        setLines((l) => l.map((x) => (x.id === botId ? { ...x, content: t } : x))),
      );
      const pending = withActionId(res.pendingAction, res.message);
      setLines((l) => l.map((x) => (x.id === botId ? { ...x, content: res.message || x.content, pending } : x)));
      if (res.conversationId && res.conversationId !== convId.current) {
        convId.current = res.conversationId;
        createdHere.current = res.conversationId;
        navigate(`/chat/${res.conversationId}`, { replace: true });
      }
      fetchConversations().then(setChats).catch(() => {});
    } catch (e) {
      setLines((l) => l.filter((x) => x.id !== botId || x.content));
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function decide(line: Line, yes: boolean) {
    const a = line.pending;
    if (!a?.action_id) return;
    setLines((l) => l.map((x) => (x.id === line.id ? { ...x, pending: null } : x)));
    try {
      const res: { message?: string; pending_action?: PendingAction | null } = yes ? await approveAction(a.action_id) : await rejectAction(a.action_id);
      const reply = res.message ?? (yes ? "Done." : "Okay, I won’t do that.");
      setLines((l) => [...l, { id: `r${Date.now()}`, role: "assistant", content: reply, pending: res.pending_action ?? null }]);
    } catch (e) {
      setLines((l) => l.map((x) => (x.id === line.id ? { ...x, pending: a } : x)));
      fail(e);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void send(draft);
  }

  return (
    <main className="page">
      <div className="chat">
        <aside className={`card chat-list${showList ? " open" : ""}`} style={{ padding: 14 }} aria-label="Your chats">
          <Link to="/chat" className="btn go" style={{ width: "100%", marginBottom: 10 }} onClick={() => setShowList(false)}>
            New chat
          </Link>
          {chats.length === 0 && <p className="muted small" style={{ padding: 10 }}>Your chats appear here.</p>}
          {chats.map((c) => (
            <Link key={c.id} to={`/chat/${c.id}`} className={c.id === id ? "active" : ""} title={`${c.title}, ${when(c.updatedAt)}`} onClick={() => setShowList(false)}>
              {c.title}
            </Link>
          ))}
        </aside>

        <section className="card thread">
          <div className="between" style={{ padding: "14px 20px", borderBottom: "1px solid var(--line)", alignItems: "center" }}>
            <h2 style={{ fontSize: 20, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0, flex: 1 }}>
              {chats.find((c) => c.id === id)?.title ?? "New chat"}
            </h2>
            <button className="btn quiet chat-toggle" onClick={() => setShowList(!showList)} aria-expanded={showList}>
              All chats
            </button>
          </div>
          <div className="msgs" aria-live="polite">
            {lines.length === 0 && (
              <div className="empty">
                <h2>What can I do for you?</h2>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "center", marginTop: 18 }}>
                  {STARTERS.map((s) => (
                    <button key={s} className="btn quiet" onClick={() => void send(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {lines.map((m) => (
              <div key={m.id} style={{ display: "contents" }}>
                <div className={`msg ${m.role === "user" ? "me" : "bot"}`}>
                  {(m.pending ? "Before I do this, I need your OK." : m.role === "user" ? m.content : m.content && <Linked text={m.content} />) || (
                    <span className="typing" aria-label="Jarvis is typing">
                      <i />
                      <i />
                      <i />
                    </span>
                  )}
                </div>
                {m.pending && (
                  <div className="card alert page" style={{ alignSelf: "flex-start", maxWidth: 520, padding: 22 }}>
                    <h3>{actionLabel(m.pending)}?</h3>
                    <p className="small muted" style={{ margin: "6px 0 14px", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                      {describeArgs(m.pending.arguments ?? {})}
                    </p>
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                      <button className="btn go" onClick={() => void decide(m, true)} disabled={!m.pending.action_id}>
                        Yes, do it
                      </button>
                      <button className="btn quiet" onClick={() => void decide(m, false)} disabled={!m.pending.action_id}>
                        Not now
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ))}
            {error && (
              <p role="alert" className="error">
                {error} {limited && <Link to="/settings/plans">See plans</Link>}
              </p>
            )}
            <div ref={end} />
          </div>
          <form className="composer" onSubmit={submit}>
            <input
              className="field"
              aria-label="Message Jarvis"
              placeholder="Message Jarvis"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              autoFocus
            />
            <button className="btn go" type="submit" disabled={busy || !draft.trim()}>
              Send
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
