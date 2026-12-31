import { Check, ChevronDown, Copy, Ellipsis, History, MessageSquarePlus, Pencil, RotateCcw, Search, Trash2, TriangleAlert, UsersRound, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, NavLink, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { AskCard, askWords } from "@/components/app/ask-card";
import { Composer } from "@/components/app/composer";
import { useConfirm } from "@/components/app/confirm";
import { GroupForm } from "@/components/app/group-form";
import { RichText } from "@/components/app/rich-text";
import { BotAvatar, GroupAvatar } from "@/components/app/status";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { answerInChat, botOf, deleteGroup, loadMessages, MAIN, movedTo, retryMessage, sendMessage, stopAnswer, useAnswering, useAnsweringBot, useStore } from "@/data/store";
import type { Bot, Chat as ChatT, Message, Resource } from "@/data/types";
import { FileChips } from "@/components/app/file-chips";
import { ReportChips } from "@/components/app/report-chips";
import { HAND_OVER, type Edits, type FileRef } from "@/lib/api";
import { ago, daysFromToday, text } from "@/lib/format";
import { useScreen, useTitle } from "@/lib/screen";
import { ListSkeleton, LoadError } from "@/components/app/page";

const STARTERS = ["What’s on my plate today?", "Send an email to Nisha", "Make me a bot that sums up AI news every morning", "Remind me to renew my passport"];

/** The bots of a group that still exist, in its order. */
const groupBots = (bots: Bot[], c: ChatT | undefined) => (c?.group ?? []).flatMap((id) => bots.find((b) => b.id === id) ?? []);

function ChatList({ onPick }: { onPick?: () => void }) {
  const chats = useStore((s) => s.chats);
  const bots = useStore((s) => s.bots);
  const [q, setQ] = useState("");
  const shown = useMemo(() => chats.filter((c) => `${c.title} ${(c.messages ?? []).map((m) => m.content).join(" ")}`.toLowerCase().includes(q.toLowerCase())).sort((a, b) => b.updated_at.localeCompare(a.updated_at)), [chats, q]);
  const groups = [["Today", shown.filter((c) => daysFromToday(c.updated_at) === 0)], ["Earlier", shown.filter((c) => daysFromToday(c.updated_at) !== 0)]] as const;
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="relative">
        <Search className="absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden="true" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search chats" aria-label="Search chats" className="pr-9 pl-9" />
        {q && <button aria-label="Clear search" onClick={() => setQ("")} className="absolute top-2 right-2 grid size-6 place-items-center rounded-sm text-muted-foreground hover:bg-accent"><X className="size-4" /></button>}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {shown.length === 0 && <p className="px-2 py-3 text-muted-foreground">{q ? `No chat is called “${q}”.` : "Your chats will be listed here."}</p>}
        {groups.map(([label, list]) => list.length > 0 && (
          <div key={label} className="mb-4">
            <h3 className="px-2 pb-1 text-xs font-medium text-muted-foreground">{label}</h3>
            <ul>
              {list.map((c) => (
                <li key={c.id} className="relative">
                  <NavLink to={`/chat/${c.id}`} onClick={onPick} className={({ isActive }) => `flex h-10 items-center gap-2.5 rounded-md px-2 -outline-offset-2 hover:bg-accent ${isActive ? "bg-accent font-medium" : ""}`}>
                    {c.group ? <GroupAvatar bots={groupBots(bots, c)} /> : <BotAvatar bot={botOf(bots, c.bot_id)} size="sm" />}<span className="truncate">{c.title}</span>
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return <Button variant="ghost" size="icon-xs" className="text-muted-foreground" aria-label={done ? "Copied" : "Copy this answer"} onClick={() => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1600); }, () => toast.error("Your browser blocked copying"))}>{done ? <Check className="text-success" /> : <Copy />}</Button>;
}

function MessageView({ m, chat, bot, live }: { m: Message; chat: ChatT; bot: Bot; live: boolean }) {
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  if (m.role === "user") return <li className="flex flex-col items-end gap-2"><FileChips files={m.files} label="Files you sent" className="max-w-[86%] justify-end" /><p className="max-w-[min(34rem,86%)] rounded-xl rounded-br-xs bg-bubble text-bubble-foreground px-4 py-2.5 text-base whitespace-pre-wrap [overflow-wrap:anywhere]"><span className="sr-only">You: </span>{m.content}</p></li>;
  const answer = async (yes: boolean, always = false, edits: Edits = {}) => {
    setBusy(true);
    const ok = await answerInChat(chat.id, m, yes, always, edits);
    setBusy(false);
    if (ok && always) toast.success(`${bot.name} won’t ask about this again`);
  };
  const about = text(m.pending?.arguments.subject ?? m.pending?.arguments.title ?? m.pending?.arguments.bot ?? m.pending?.arguments.name ?? m.pending?.arguments.message);
  return (
    <li className="group flex gap-3.5">
      <BotAvatar bot={bot} size="sm" />
      <div className="min-w-0 flex-1">
        {m.by ? <p className="mb-0.5 font-medium">{bot.name}</p> : <span className="sr-only">{bot.name}: </span>}
        {m.error ? (
          <div role="alert" className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg bg-destructive-soft p-4">
            <TriangleAlert className="size-5 shrink-0 text-destructive" aria-hidden="true" /><p className="min-w-0 flex-1 basis-56">{m.content}</p>
            {m.limit ? <Button asChild size="sm" variant="outline"><Link to="/settings/plan">See plans</Link></Button> : <Button size="sm" variant="outline" onClick={() => retryMessage(chat.id, m.id)}><RotateCcw />Try again</Button>}
          </div>
        ) : <RichText text={m.content} className="text-base" />}
        <FileChips files={m.files} show label="Files made for you" className="mt-3" />
        <ReportChips reports={m.reports} className="mt-3" />
        {m.made_bot && <Button asChild size="sm" variant="outline" className="mt-3"><Link to={`/bots/${encodeURIComponent(m.made_bot)}`}>Open the bot’s page</Link></Button>}
        {m.pending && !live && (m.answer ? (
          <p className="mt-3 flex items-center gap-2 text-muted-foreground">{m.answer === "approved" ? <Check className="size-4 text-success" aria-hidden="true" /> : <X className="size-4" aria-hidden="true" />}{m.answer === "approved" ? "You said yes" : "You said no"}{about && `: ${about}`}</p>
        ) : (
          <div className="mt-4 rounded-2xl bg-attention-soft p-3">
            <h3 className="px-2 pt-0.5 pb-3 text-base font-semibold">{askWords(m.pending).title}</h3>
            <AskCard action={m.pending} busy={busy} botName={bot.name} onYes={(always, edits) => (m.pending!.tool_name === HAND_OVER ? navigate("/browser") : void answer(true, always, edits))} onNo={() => void answer(false)} />
          </div>
        ))}
        {!m.error && !live && <div className="mt-1.5 -ml-1.5 flex items-center gap-1 text-xs text-muted-foreground"><CopyButton text={m.content} />{m.at && ago(m.at)}</div>}
      </div>
    </li>
  );
}

const NEED: Resource[] = ["chats"];
export default function Chat() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const chats = useStore((s) => s.chats);
  const bots = useStore((s) => s.bots);
  const chat = chats.find((c) => c.id === id);
  const bot = botOf(bots, chat?.bot_id ?? params.get("bot") ?? MAIN);
  const answering = useAnswering(id);
  const turn = useAnsweringBot(id);
  const members = groupBots(bots, chat);
  const [form, setForm] = useState<"new" | "change" | null>(null);
  const confirm = useConfirm();
  const [history, setHistory] = useState(false);
  const { status, error, retry } = useScreen(NEED);
  const bottom = useRef<HTMLDivElement>(null);
  const asked = useRef("");
  useTitle(chat?.title ?? "Chat");

  // Home and search send you here with a question already typed.
  const q = params.get("q");
  const ready = status === "ready";
  useEffect(() => {
    if (!q || !ready || asked.current === q) return;
    asked.current = q;
    navigate(`/chat/${sendMessage(q, null, bot.id)}`, { replace: true });
  }, [q, ready, bot.id, navigate]);

  // Follow the answer as it's written, unless you've scrolled up to read.
  const last = chat?.messages?.[chat.messages.length - 1];
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [id, chat?.messages?.length, status, Boolean(last?.pending)]);
  useEffect(() => {
    const el = document.documentElement;
    if (answering && el.scrollHeight - el.scrollTop - el.clientHeight < 160) el.scrollTop = el.scrollHeight;
  }, [last?.content, answering]);

  // Messages are fetched when a chat is opened.
  const unread = chat !== undefined && chat.messages === null;
  const [problem, setProblem] = useState("");
  const load = useCallback(() => { setProblem(""); if (id) void loadMessages(id).then(setProblem); }, [id]);
  useEffect(() => { if (unread) load(); }, [unread, load]);

  const real = movedTo(id);
  if (real) return <Navigate to={`/chat/${real}`} replace />;
  if (id && !chat && status === "ready") return <Navigate to="/chat" replace />;
  /** Who said it. A bot that is gone keeps its name. */
  const speaker = (m: Message): Bot => (m.by ? bots.find((b) => b.id === m.by!.id) ?? { ...bot, id: m.by.id, name: m.by.name, color: "#475069", is_main: false, paused: true } : bot);
  const remove = () => chat && confirm.ask({ title: `Delete “${chat.title}”?`, body: "Everything said in this group chat goes away. The bots stay, and so do files they made.", yes: "Delete group chat", onYes: async () => { if (await deleteGroup(chat.id)) navigate("/chat"); } });
  const send = (text: string, files: FileRef[] = []) => {
    const to = sendMessage(text, chat?.id ?? null, bot.id, files);
    if (!chat) navigate(`/chat/${to}`);
  };

  return (
    <div className="flex flex-1">
      <aside aria-label="Your chats" className="sticky top-0 hidden h-dvh w-68 shrink-0 flex-col gap-3 border-r p-3 pt-4 xl:flex">
        <div className="grid gap-2">
          <Button asChild variant="outline" className="justify-start"><Link to="/chat"><MessageSquarePlus />New chat</Link></Button>
          <Button variant="outline" className="justify-start" onClick={() => setForm("new")}><UsersRound />New group chat</Button>
        </div>
        <ChatList />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-14 z-20 flex h-14 items-center gap-2 border-b bg-background px-2 sm:px-6 lg:top-0">
          <Sheet open={history} onOpenChange={setHistory}>
            <SheetTrigger asChild><Button variant="ghost" size="icon" className="xl:hidden" aria-label="Your chats"><History /></Button></SheetTrigger>
            <SheetContent side="left" className="gap-0 p-3 pt-2"><SheetHeader className="px-1"><SheetTitle className="text-lg">Your chats</SheetTitle><SheetDescription className="sr-only">Open one of your chats</SheetDescription></SheetHeader><Button variant="outline" className="mb-3 justify-start" onClick={() => { setHistory(false); setForm("new"); }}><UsersRound />New group chat</Button><ChatList onPick={() => setHistory(false)} /></SheetContent>
          </Sheet>
          <h1 className="sr-only">{chat ? chat.title : "New chat"}</h1>
          {chat?.group ? (
            <>
              <p className="flex min-w-0 items-center gap-2.5 px-1"><GroupAvatar bots={members} /><span className="min-w-0"><span className="block truncate font-medium">{chat.title}</span><span className="block truncate text-xs text-muted-foreground">{members.map((b) => b.name).join(", ") || "No bots left"}</span></span></p>
              <DropdownMenu>
                <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="ml-auto" aria-label="Group chat options"><Ellipsis /></Button></DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onSelect={() => setForm("change")}><Pencil />Change name or bots</DropdownMenuItem>
                  <DropdownMenuItem variant="destructive" onSelect={remove}><Trash2 />Delete group chat</DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          ) : chat ? <p className="flex min-w-0 items-center gap-2.5 px-1 font-medium"><BotAvatar bot={bot} size="sm" /><span className="truncate">{chat.title}</span></p> : (
            <DropdownMenu>
              <DropdownMenuTrigger asChild><Button variant="ghost" className="px-2"><BotAvatar bot={bot} size="sm" />{bot.name}<ChevronDown className="text-muted-foreground" /></Button></DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-72">
                {bots.map((b) => <DropdownMenuItem key={b.id} onSelect={() => setParams(b.is_main ? {} : { bot: b.id })}><BotAvatar bot={b} size="sm" /><span className="min-w-0"><span className="block font-medium">{b.name}</span><span className="line-clamp-1 text-xs text-muted-foreground">{b.paused ? "Paused" : b.job || "Your main assistant"}</span></span></DropdownMenuItem>)}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          <Button asChild variant="ghost" size="icon" className={chat?.group ? "xl:hidden" : "ml-auto xl:hidden"}><Link to="/chat" aria-label="New chat"><MessageSquarePlus /></Link></Button>
        </header>

        <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-4 sm:px-6">
          {status === "loading" || (unread && !problem) ? <div className="pt-8" role="status" aria-label="Loading chat"><ListSkeleton rows={4} /></div> : status === "error" || problem ? (
            <div className="pt-8"><LoadError what={status === "error" ? "Chat" : "This chat"} why={status === "error" ? error : problem} retry={status === "error" ? retry : load} /></div>
          ) : chat?.group && !chat.messages!.length && !answering ? (
            <div className="flex flex-1 flex-col justify-center py-10">
              <ul className="flex flex-wrap gap-2">{members.map((b) => <li key={b.id}><BotAvatar bot={b} /></li>)}</ul>
              <h2 className="mt-5 text-2xl font-semibold tracking-[-0.022em]">{chat.title}</h2>
              {members.length ? <p className="mt-1.5 max-w-[56ch] text-base text-muted-foreground">Name the bots that should answer, such as “{members[0].name}, find the facts{members[1] ? `. ${members[1].name}, write them up` : ""}”. They answer in that order, and each reads what was said before it. Name nobody, and the one that fits best answers.</p>
                : <p className="mt-1.5 max-w-[56ch] text-base text-muted-foreground">There are no bots left in this group chat. Add some to carry on.</p>}
            </div>
          ) : chat ? (
            <ol className="flex-1 space-y-7 py-8" aria-label="Messages">
              {chat.messages!.map((m) => <MessageView key={m.id} m={m} chat={chat} bot={speaker(m)} live={answering === "writing" && m === last} />)}
              {answering === "thinking" && <li className="flex items-center gap-3.5">{chat.group && !turn ? <GroupAvatar bots={members} /> : <BotAvatar bot={turn ? botOf(bots, turn) : bot} size="sm" />}<AnimatedShinyText className="text-base" role="status">{turn ? `${botOf(bots, turn).name} is thinking` : "Thinking"}</AnimatedShinyText></li>}
            </ol>
          ) : (
            <div className="flex flex-1 flex-col justify-center py-10">
              <BotAvatar bot={bot} size="lg" />
              <h2 className="mt-5 text-2xl font-semibold tracking-[-0.022em]">{bot.is_main ? "What do you need?" : `Talk to ${bot.name}`}</h2>
              <p className="mt-1.5 max-w-[56ch] text-base text-muted-foreground">{bot.is_main ? "Ask a question, or hand over something that takes a while. Longer jobs become tasks that run in the background." : bot.job}</p>
              {bot.paused ? <p className="mt-6">{bot.name} is paused. <Link to={`/bots/${bot.id}`} className="font-medium text-link underline underline-offset-3">Start it again</Link> to chat.</p> : (
                <ul className="mt-7 grid gap-2 sm:grid-cols-2">{STARTERS.map((s) => <li key={s}><button onClick={() => send(s)} className="h-full w-full rounded-lg border p-3.5 text-left hover:border-input/60 hover:bg-muted">{s}</button></li>)}</ul>
              )}
            </div>
          )}
          <div className="sticky bottom-15 z-10 bg-background pb-4 max-lg:mb-15 lg:bottom-0">
            <Composer attach key={chat?.key ?? id ?? "new"} autoFocus={window.matchMedia("(pointer: fine)").matches} label={`Message ${chat?.group ? chat.title : bot.name}`} mentions={members.map((b) => b.name)} examples={[chat?.group ? "Message the group" : chat ? "Reply, or ask for something else" : `Message ${bot.name}`]} onSend={send} busy={Boolean(answering)} onStop={() => id && stopAnswer(id)} disabled={(chat?.group ? !members.length : bot.paused) || status !== "ready"} />
          </div>
          <div ref={bottom} className="scroll-mb-40" />
        </div>
      </div>
      {form && <GroupForm group={form === "change" ? chat : undefined} onClose={() => setForm(null)} onSaved={(to) => { setForm(null); navigate(`/chat/${to}`); }} />}
      {confirm.dialog}
    </div>
  );
}
