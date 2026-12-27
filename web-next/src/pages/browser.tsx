import { Globe, Hand, Loader, MousePointer2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { askWords, TaskAsk } from "@/components/app/ask-card";
import { useConfirm } from "@/components/app/confirm";
import { Field } from "@/components/app/field";
import { EmptyState, Page, Section } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { answerTask, clearLogins, handBack, openBrowser, refresh, takeControl, useStore } from "@/data/store";
import type { BrowserStatus, Resource } from "@/data/types";
import { HAND_OVER } from "@/lib/api";
import { clock, text } from "@/lib/format";
import { cn } from "@/lib/utils";

type Session = NonNullable<BrowserStatus["session"]>;

/** The provider's live view. The address is a key to the browser, so it is never shown, logged or stored. */
function liveView(url: string, held: boolean): string {
  const view = new URL(url);
  view.searchParams.set("interactive", String(held));
  if (held) view.searchParams.set("hideInteractionDialog", "true");
  return view.toString();
}
function Screen({ session }: { session: Session }) {
  // Keep the first address for this browser: a new one would reload the picture on every refresh.
  const [first, setFirst] = useState({ id: "", url: "" });
  if (session.view_url && first.id !== session.id) setFirst({ id: session.id, url: session.view_url });
  const shape = "block aspect-[16/10] w-full bg-muted";
  if (session.view_url) return <iframe title={session.held ? "The browser. You are in control" : "The browser, live"} src={liveView(first.id === session.id ? first.url : session.view_url, session.held)} referrerPolicy="no-referrer" className={shape} />;
  if (session.screen) return <img src={session.screen} alt="What the browser shows right now" className={cn(shape, "object-contain")} />;
  return <p role="status" className={cn(shape, "flex items-center justify-center gap-2.5 text-muted-foreground")}><Loader className="size-4 animate-spin" aria-hidden="true" />Waiting for the picture</p>;
}

const NEED: Resource[] = ["browser", "tasks"];
const ABOUT = "Your bots use this browser for websites. Watch them work, or take over at any time.";
export default function Browser() {
  const b = useStore((s) => s.browser);
  const task = useStore((s) => s.tasks).find((t) => t.id === b?.task?.id);
  const navigate = useNavigate();
  const confirm = useConfirm();
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const session = b?.session ?? null;
  const open = session !== null;

  // Look often while a browser is open, rarely when it isn't.
  useEffect(() => {
    if (busy) return;
    const t = setInterval(() => { if (!document.hidden) void refresh("browser"); }, open ? 3000 : 8000);
    return () => clearInterval(t);
  }, [open, busy]);

  async function act(run: () => Promise<boolean>) {
    setBusy(true);
    const ok = await run();
    setBusy(false);
    return ok;
  }
  async function start(e: FormEvent) {
    e.preventDefault();
    if (!/^(https?:\/\/)?[\w-]+(\.[\w-]+)+([/:?#]\S*)?$/i.test(url.trim())) return setError("Enter a website, such as example.com.");
    if (await act(() => openBrowser(url.trim()))) setUrl("");
  }

  if (!b) return <Page title="Browser" need={NEED} description={ABOUT}>{null}</Page>;
  if (!b.set_up) return <Page title="Browser" need={NEED} description={ABOUT}><EmptyState icon={Globe} title="The browser isn’t set up on this server">Your bots can still search the web and read pages. Pressing buttons and filling in forms needs a browser.</EmptyState></Page>;
  if (!b.allowed) return <Page title="Browser" need={NEED} description={ABOUT}><EmptyState icon={Globe} title="Let your bots use websites" action={<Button asChild><Link to="/settings/plan">See the Pro plan</Link></Button>}>On Pro, your bots can open websites, press buttons and fill in forms while you watch. You take over for passwords and payments.</EmptyState></Page>;

  const own = session !== null && !session.task_id;
  const held = session?.held ?? false;
  const ask = b.task?.pending_action ?? null;
  const yourTurn = ask?.tool_name === HAND_OVER;
  const finish = () => void act(handBack).then((ok) => {
    if (!ok) return;
    if (own) return void toast.success("Browser closed", { description: "Your logins are saved for your bots." });
    toast.success("Handed back", { description: "The bot is carrying on." });
    if (yourTurn && b.task) navigate(`/tasks/${b.task.id}`);
  });
  const site = text(ask?.arguments.website);

  return (
    <Page title="Browser" need={NEED} description={ABOUT}>
      <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          {session ? (
            <>
              <div className={cn("overflow-hidden rounded-xl border shadow-md transition-shadow", held && "ring-3 ring-ring")}>
                <div className="flex items-center gap-2.5 border-b bg-muted px-3 py-2"><Globe className="ml-1 size-4 shrink-0 text-muted-foreground" aria-hidden="true" /><span className="min-w-0 flex-1 truncate">{b.task ? <Link to={`/tasks/${b.task.id}`} className="font-medium hover:underline">{b.task.title}</Link> : "Opened by you"}</span>{held ? <Button size="sm" disabled={busy} onClick={finish}>{busy && <Loader className="animate-spin" />}{own ? "Close browser" : "Hand back"}</Button> : <Button size="sm" disabled={busy} onClick={() => void act(takeControl).then((ok) => ok && toast.success("You’re in control"))}>{busy ? <Loader className="animate-spin" /> : <MousePointer2 />}Take control</Button>}</div>
                <Screen key={session.id} session={session} />
              </div>
              <p role="status" className="mt-3.5 flex items-start gap-2.5">{held ? <><MousePointer2 className="mt-0.5 size-4 shrink-0 text-link" aria-hidden="true" /><span>You’re in control{!own && " and the bot is paused"}. What you type goes straight to the website, not to the bot.{session.view_url ? " A mouse and keyboard work best." : " Use the Chrome window on this machine."}</span></> : ask ? <><Hand className="mt-0.5 size-4 shrink-0 text-attention-foreground" aria-hidden="true" />Waiting for you.</> : "A bot is using this browser."}</p>
              <p className="mt-1.5 text-muted-foreground">It closes by {clock(session.ends_by)} at the latest.</p>
            </>
          ) : (
            <div className="rounded-xl bg-muted p-6 sm:p-8">
              <Globe className="size-6 text-link" aria-hidden="true" />
              <h2 className="mt-4 text-lg font-semibold">Nothing is open</h2>
              <p className="mt-1 max-w-[56ch] text-muted-foreground">The browser opens by itself when a task needs a website. You can also open a site now and sign in, so your bots can use it later.</p>
              <form onSubmit={(e) => void start(e)} noValidate className="mt-6 flex max-w-lg flex-wrap items-start gap-2"><Field label="Website to sign in to" error={error} className="flex-1 basis-56">{(p) => <Input {...p} inputMode="url" autoComplete="off" autoCapitalize="none" placeholder="example.com" value={url} onChange={(e) => { setUrl(e.target.value); setError(""); }} />}</Field><Button type="submit" disabled={busy} className="mt-[1.3125rem]">{busy && <Loader className="animate-spin" />}{busy ? "Opening" : "Open"}</Button></form>
            </div>
          )}
        </div>
        <div className="min-w-0 space-y-9">
          {ask && (yourTurn ? (
            <section aria-label="Needs you" className="rounded-2xl bg-attention-soft p-5">
              <h2 className="text-lg font-semibold tracking-[-0.012em]">{askWords({ tool_name: HAND_OVER }).title}</h2>
              {site && <p className="mt-1 font-medium [overflow-wrap:anywhere]">{site}</p>}
              <p className="mt-1.5 text-base [overflow-wrap:anywhere]">{text(ask.arguments.bot_says) || "Do your part on the page, then hand it back."}</p>
              {task?.pending_action && <Button size="sm" variant="ghost" className="mt-3 -ml-2.5" disabled={busy} onClick={() => confirm.ask({ title: "Stop this task?", body: "It keeps what it finished so far, but won’t do the rest.", yes: "Stop task", no: "Keep it", onYes: () => void act(() => answerTask(task, false)).then((ok) => { if (ok) { toast.success("The task is stopped"); void refresh("browser"); } }) })}>Stop this task</Button>}
            </section>
          ) : task && <section aria-label="Needs you" className="rounded-2xl bg-attention-soft p-3"><h2 className="px-2 pt-0.5 pb-3 text-base font-semibold">{askWords(ask).title}</h2><TaskAsk task={task} /></section>)}
          <Section title={open ? "What it’s doing" : "What it did last"}>{b.log.length === 0 ? <p className="text-muted-foreground">Nothing yet.</p> : <ol className="space-y-2.5">{b.log.slice(0, 8).map((l, i) => <li key={l.at + i} className="flex gap-3"><time dateTime={l.at} className="tnum w-17 shrink-0 text-muted-foreground">{clock(l.at)}</time><span className="min-w-0 [overflow-wrap:anywhere]">{l.text}</span></li>)}</ol>}</Section>
          <Section title="Saved logins">
            {b.saved_logins ? <><p className="mb-4 text-muted-foreground">Sites you signed in to here stay signed in, for all your bots and nobody else. They never see your passwords.</p><Button size="sm" variant="outline" disabled={open || busy} onClick={() => confirm.ask({ title: "Sign out of every site?", body: "Your bots can’t use these sites until you sign in to them again.", yes: "Sign out everywhere", no: "Keep them", onYes: () => void act(clearLogins).then((ok) => ok && toast.success("Signed out everywhere")) })}>Sign out everywhere</Button>{open && <p className="mt-2 text-xs text-muted-foreground">You can do this once the browser is closed.</p>}</> : <p className="text-muted-foreground">None. When you sign in to a site here, it stays signed in for your bots and nobody else.</p>}
          </Section>
          {b.limit_minutes !== null && <p className="text-muted-foreground">{hours(b.used_minutes)} of {hours(b.limit_minutes)} used this month. Time in control counts too.</p>}
        </div>
      </div>
      {confirm.dialog}
    </Page>
  );
}
const hours = (m: number) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`);
