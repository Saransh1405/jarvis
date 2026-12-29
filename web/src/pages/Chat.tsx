import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  PlanLimitError,
  UnauthorizedError,
  askTitle,
  FILE_ACCEPT,
  approveAction,
  canAlwaysAllow,
  fetchBots,
  fetchConversations,
  fetchMessages,
  rejectAction,
  streamChat,
  withActionId,
  type Bot,
  type ChatMessage,
  type Conversation,
  type Edits,
  type FileRef,
  type PendingAction,
} from "../lib/api";
import FileChips from "../components/FileChips";
import { aboutFiles, useAttachments } from "../lib/attachments";
import { Linked } from "../components/ui";
import { useAuth } from "../lib/auth";
import Draft, { startEdits } from "../components/Draft";
import { argRows, when } from "../lib/format";

type Line = ChatMessage & { pending?: PendingAction | null; madeBot?: string | null; edits?: Edits | null };

const BOT_YES: Record<string, string> = { create_bot: "Create bot", change_bot: "Save changes" };

const STARTERS = ["What’s on my plate today?", "Make me a bot that sums up AI news every morning", "What’s in the news today?", "Remind me to drink water at 3 pm", "Remember that I prefer trains to flights", "What is 18% of 2,450?"];

export default function Chat({ botId }: { botId: string }) {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { signOut } = useAuth();
  const [chats, setChats] = useState<Conversation[]>([]);
  const [bots, setBots] = useState<Bot[]>([]);
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState(params.get("q") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [limited, setLimited] = useState(false);
  const [showList, setShowList] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const convId = useRef<string | null>(id ?? null);
  const sentFromHome = useRef(false);
  const files = useAttachments();
  const picker = useRef<HTMLInputElement>(null);
  const createdHere = useRef<string | null>(null);

  const bot = bots.find((b) => (botId ? b.id === botId : b.is_main));
  const toBot = botId ? `?bot=${encodeURIComponent(botId)}` : "";

  const fail = (e: unknown) => {
    if (e instanceof UnauthorizedError) signOut();
    else {
      setLimited(e instanceof PlanLimitError);
      setError(e instanceof Error ? e.message : "Something went wrong.");
    }
  };

  useEffect(() => {
    fetchConversations(botId).then(setChats).catch(fail);
    fetchBots().then(setBots).catch(() => {}); // only for names; chat works without them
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
      setParams(botId ? { bot: botId } : {}, { replace: true });
      void send(draft);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function send(text: string) {
    const sent = files.ready;
    const message = text.trim() || (sent.length ? aboutFiles(sent) : "");
    if (!message || busy || files.uploading) return;
    setDraft("");
    files.clear();
    setError("");
    setBusy(true);
    const replyId = `b${Date.now()}`;
    setLines((l) => [...l, { id: `u${Date.now()}`, role: "user", content: message, metadata: { files: sent } }, { id: replyId, role: "assistant", content: "" }]);
    try {
      const res = await streamChat(
        message,
        convId.current,
        (t) => setLines((l) => l.map((x) => (x.id === replyId ? { ...x, content: t } : x))),
        botId,
        sent,
      );
      const pending = withActionId(res.pendingAction, res.message);
      setLines((l) => l.map((x) => (x.id === replyId ? { ...x, content: res.message || x.content, pending, metadata: { files: res.files } } : x)));
      if (res.conversationId && res.conversationId !== convId.current) {
        convId.current = res.conversationId;
        createdHere.current = res.conversationId;
        navigate(`/chat/${res.conversationId}${toBot}`, { replace: true });
      }
      fetchConversations(botId).then(setChats).catch(() => {});
    } catch (e) {
      setLines((l) => l.filter((x) => x.id !== replyId || x.content));
      files.restore(sent);
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  const setEdits = (line: Line, edits: Edits | null) => setLines((l) => l.map((x) => (x.id === line.id ? { ...x, edits } : x)));
  const blank = (m: Line) => Object.values(m.edits ?? {}).some((v) => !v.trim());

  async function decide(line: Line, yes: boolean, always = false) {
    const a = line.pending;
    if (!a?.action_id) return;
    setLines((l) => l.map((x) => (x.id === line.id ? { ...x, content: `${askTitle(a)} You said ${yes ? "yes" : "no"}.`, pending: null } : x)));
    try {
      const res: { message?: string; bot_id?: string | null; pending_action?: PendingAction | null; files?: FileRef[] } = yes ? await approveAction(a.action_id, always, line.edits ?? {}) : await rejectAction(a.action_id);
      const reply = res.message ?? (yes ? "Done." : "Okay, I won’t do that.");
      setLines((l) => [...l, { id: `r${Date.now()}`, role: "assistant", content: reply, pending: res.pending_action ?? null, madeBot: res.bot_id, metadata: { files: res.files } }]);
      if (res.bot_id) fetchBots().then(setBots).catch(() => {}); // it may be new, or have a new name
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
          {bots.length > 1 && (
            <select
              className="field"
              aria-label="Which bot to chat with"
              style={{ marginBottom: 10 }}
              value={bot?.id ?? ""}
              onChange={(e) => {
                const next = bots.find((b) => b.id === e.target.value);
                navigate(next && !next.is_main ? `/chat?bot=${encodeURIComponent(next.id)}` : "/chat");
              }}
            >
              {!bot && <option value="">Choose a bot</option>}
              {bots.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
          )}
          <Link to={`/chat${toBot}`} className="btn go" style={{ width: "100%", marginBottom: 10 }} onClick={() => setShowList(false)}>
            New chat
          </Link>
          {chats.length === 0 && <p className="muted small" style={{ padding: 10 }}>Your chats appear here.</p>}
          {chats.map((c) => (
            <Link key={c.id} to={`/chat/${c.id}${toBot}`} className={c.id === id ? "active" : ""} title={`${c.title}, ${when(c.updatedAt)}`} onClick={() => setShowList(false)}>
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
                <h2>{bot && !bot.is_main ? `What should ${bot.name} do?` : "What can I do for you?"}</h2>
                {bot?.job && <p className="muted" style={{ marginTop: 6 }}>{bot.job}</p>}
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "center", marginTop: 18 }}>
                  {(botId ? [] : STARTERS).map((s) => (
                    <button key={s} className="btn quiet" onClick={() => void send(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {lines.map((m) => (
              <div key={m.id} style={{ display: "contents" }}>
                {m.role === "user" && !!m.metadata?.files?.length && <FileChips files={m.metadata.files} onError={fail} />}
                <div className={`msg ${m.role === "user" ? "me" : "bot"}`}>
                  {(m.pending ? "Before I do this, I need your OK." : m.role === "user" ? m.content : m.content && <Linked text={m.content} />) || (
                    <span className="typing" aria-label="Jarvis is typing">
                      <i />
                      <i />
                      <i />
                    </span>
                  )}
                </div>
                {m.role !== "user" && !!m.metadata?.files?.length && <FileChips files={m.metadata.files} mine={false} onError={fail} />}
                {m.madeBot && <Link to={`/bots/${encodeURIComponent(m.madeBot)}`} className="btn quiet" style={{ alignSelf: "flex-start" }}>Open the bot’s page</Link>}
                {m.pending && (
                  <div className="card alert page" style={{ alignSelf: "flex-start", maxWidth: 520, padding: 22 }}>
                    <h3>{askTitle(m.pending)}</h3>
                    {m.pending.reason && <p className="small" style={{ overflowWrap: "anywhere" }}><strong>Why I’m asking:</strong> {m.pending.reason}</p>}
                    {BOT_YES[m.pending.tool_name] ? (
                      <dl style={{ margin: "10px 0 16px", display: "grid", gap: 12 }}>
                        {argRows(m.pending.arguments ?? {}).map(([label, text]) => (
                          <div key={label}>
                            <dt className="small" style={{ fontWeight: 600 }}>{label}</dt>
                            <dd className="small" style={{ margin: "2px 0 0", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{text}</dd>
                          </div>
                        ))}
                      </dl>
                    ) : (
                      <div style={{ marginBottom: 14 }}>
                        <Draft className="small muted" ask={m.pending} edits={m.edits ?? null} onEdit={(e) => setEdits(m, e)} />
                      </div>
                    )}
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                      <button className="btn go" onClick={() => void decide(m, true)} disabled={!m.pending.action_id || blank(m)}>
                        {BOT_YES[m.pending.tool_name] ?? "Yes, do it"}
                      </button>
                      {!!m.pending.editable?.length && (
                        <button className="btn quiet" onClick={() => setEdits(m, m.edits ? null : startEdits(m.pending!))}>{m.edits ? "Undo my changes" : "Change the text"}</button>
                      )}
                      {canAlwaysAllow(m.pending) && (
                        <button className="btn quiet" onClick={() => void decide(m, true, true)} disabled={!m.pending.action_id || blank(m)}>
                          Yes, and don’t ask again
                        </button>
                      )}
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
          {files.items.length > 0 && (
            <ul className="attached" aria-label="Attached files">
              {files.items.map((a) => (
                <li key={a.key} className={a.error ? "bad" : ""}>
                  <span className="name">{a.name}</span>
                  <span className="small" role="status">{a.error ?? (a.ref ? "" : "Uploading…")}</span>
                  <button type="button" aria-label={`Remove ${a.name}`} onClick={() => files.remove(a)}>×</button>
                </li>
              ))}
            </ul>
          )}
          <form className={`composer${files.over ? " over" : ""}`} onSubmit={submit}>
            {files.on && (
              <>
                <input ref={picker} type="file" multiple hidden accept={FILE_ACCEPT} onChange={(e) => { files.add([...(e.target.files ?? [])]); e.target.value = ""; }} />
                <button type="button" className="btn quiet clip" aria-label="Attach files" title="Attach images, PDFs or Office files. You can also paste or drop them." onClick={() => picker.current?.click()}>
                  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m21 11-9.2 9.2a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" /></svg>
                </button>
              </>
            )}
            <input
              className="field"
              aria-label={`Message ${bot?.name ?? "Jarvis"}`}
              placeholder={`Message ${bot?.name ?? "Jarvis"}`}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              autoFocus
            />
            <button className="btn go" type="submit" disabled={busy || files.uploading || !(draft.trim() || files.ready.length)}>
              Send
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
