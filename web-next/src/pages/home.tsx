import { Bell, ChevronLeft, ChevronRight, CheckCheck, CircleCheck, Circle, Repeat } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { askWords, TaskAsk } from "@/components/app/ask-card";
import { Composer } from "@/components/app/composer";
import { Page, Rows, Section } from "@/components/app/page";
import { BotAvatar, TaskBadge } from "@/components/app/status";
import { Suggestions } from "@/components/app/suggestions";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { botOf, isWorking, useNeed, useStore } from "@/data/store";
import type { Resource, Task } from "@/data/types";
import { ago, clock, dayName, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

const EXAMPLES = ["Find a dentist nearby who opens on Saturdays", "Remind me to renew my passport", "What’s on my plate today?", "Write to Nisha about the signed contract"];

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

/** Everything waiting on you, one decision at a time. */
function NeedsYou({ waiting }: { waiting: Task[] }) {
  const bots = useStore((s) => s.bots);
  const [i, setI] = useState(0);
  const at = Math.min(i, waiting.length - 1);
  const t = waiting[at];
  if (!t) return null;
  return (
    <section aria-label="Needs you" className="rounded-2xl bg-attention-soft p-3 sm:p-4">
      <div className="flex items-start justify-between gap-3 px-2 pt-1 pb-3.5">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold tracking-[-0.012em]">{t.pending_action && askWords(t.pending_action).title}</h2>
          <p className="text-attention-foreground">For <Link to={`/tasks/${t.id}`} className="font-medium underline underline-offset-3 hover:no-underline">{t.title}</Link></p>
        </div>
        {waiting.length > 1 && (
          <div className="flex shrink-0 items-center gap-0.5">
            <span className="tnum mr-1 text-attention-foreground" aria-live="polite">{at + 1} of {waiting.length}</span>
            <Button variant="ghost" size="icon-sm" className="hover:bg-attention-line/60" aria-label="Previous request" onClick={() => setI((at - 1 + waiting.length) % waiting.length)}><ChevronLeft /></Button>
            <Button variant="ghost" size="icon-sm" className="hover:bg-attention-line/60" aria-label="Next request" onClick={() => setI((at + 1) % waiting.length)}><ChevronRight /></Button>
          </div>
        )}
      </div>
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.div key={t.id} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -14, scale: 0.985 }} transition={{ duration: 0.24, ease: [0.22, 0.9, 0.3, 1] }}>
          {t.pending_action ? <TaskAsk task={t} botName={botOf(bots, t.bot_id).name} /> : <p className="rounded-lg bg-card p-5">Open the task to see what it needs.</p>}
        </motion.div>
      </AnimatePresence>
    </section>
  );
}

function WorkingRow({ t }: { t: Task }) {
  const bots = useStore((s) => s.bots);
  const done = t.steps.filter((s) => s.status === "done").length;
  const now = t.steps.find((s) => s.status === "running");
  return (
    <li>
      <Link to={`/tasks/${t.id}`} className="flex items-center gap-3.5 p-4 -outline-offset-2 hover:bg-muted">
        <BotAvatar bot={botOf(bots, t.bot_id)} />
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{t.title}</span>
          <AnimatedShinyText className="block truncate">{now?.name ?? (t.status === "queued" ? "Starting" : "Planning")}</AnimatedShinyText>
        </span>
        {!t.goal && t.steps.length > 0 && <span className="flex w-20 shrink-0 gap-1" role="img" aria-label={`Step ${Math.min(done + 1, t.steps.length)} of ${t.steps.length}`}>
          {t.steps.map((s) => <span key={s.id} className={cn("h-1.5 flex-1 rounded-full transition-colors duration-500", s.status === "done" ? "bg-data" : s.status === "running" ? "bg-data/45" : "bg-secondary")} />)}
        </span>}
      </Link>
    </li>
  );
}

function ComingUp() {
  const reminders = useStore((s) => s.reminders);
  const routines = useStore((s) => s.routines);
  const bots = useStore((s) => s.bots);
  const items = useMemo(() => {
    const runs = routines.flatMap((r) => { const at = r.paused ? null : r.next_run_at; return at && !botOf(bots, r.bot_id).paused ? [{ id: r.id, at, text: r.name, kind: "routine" as const }] : []; });
    return [...reminders.map((r) => ({ id: r.id, at: r.due_at, text: r.message, kind: r.recurring ? ("repeats" as const) : ("reminder" as const) })), ...runs].sort((a, b) => a.at.localeCompare(b.at)).slice(0, 6);
  }, [reminders, routines, bots]);
  const days = [...new Set(items.map((i) => dayName(i.at)))];
  return (
    <Section title="Coming up">
      {items.length === 0 && <p className="text-muted-foreground">Nothing planned. Try “remind me to water the plants at 7”.</p>}
      <div className="space-y-5">
        {days.map((d) => (
          <div key={d}>
            <h3 className="mb-1.5 font-medium text-muted-foreground">{d}</h3>
            <ul className="space-y-0.5">
              {items.filter((i) => dayName(i.at) === d).map((i) => (
                <li key={i.id} className="group flex min-h-9 items-center gap-3">
                  <time dateTime={i.at} className="tnum w-17 shrink-0 text-muted-foreground">{clock(i.at)}</time>
                  <span className="min-w-0 flex-1">{i.kind === "routine" ? <Link to="/routines" className="hover:underline">{i.text}</Link> : i.text}</span>
                  {i.kind === "routine" ? <Repeat className="mr-2.5 size-4 text-muted-foreground" aria-label="Routine" /> : i.kind === "repeats" ? <Repeat className="mr-2.5 size-4 text-muted-foreground" aria-label="Repeats" /> : null}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Section>
  );
}

/** The first visit: three things worth doing, ticked off as they happen. */
function FirstSteps() {
  const google = useStore((s) => s.connections).some((c) => c.connected && !c.expired);
  const tasks = useStore((s) => s.tasks);
  const routines = useStore((s) => s.routines);
  const steps = [
    { done: tasks.length > 0, to: "/chat?q=Compare%20three%20running%20shoes%20under%20%E2%82%B98%2C000", title: "Hand over one errand", text: "Try “Compare three running shoes under ₹8,000”. It runs in the background while you do something else.", go: "Try it" },
    { done: google, to: "/apps", title: "Connect your calendar or email", text: "Then Jarvis can find times, spot bills and draft replies. It still asks before it sends anything.", go: "Choose an app" },
    { done: routines.length > 0, to: "/routines?new=1", title: "Make something repeat", text: "Bills on Mondays, news at 9:30, or whatever you check by hand today.", go: "Create a routine" },
  ];
  return (
    <Section title="A good place to start">
      <Rows>
        {steps.map((s) => (
          <li key={s.title} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:p-5">
            {s.done ? <CircleCheck className="size-6 text-success" aria-label="Done" /> : <Circle className="size-6 text-input" aria-label="Not done yet" />}
            <div className="min-w-0 flex-1 basis-64"><h3 className={cn("text-base font-medium", s.done && "text-muted-foreground")}>{s.title}</h3>{!s.done && <p className="max-w-[60ch] text-muted-foreground">{s.text}</p>}</div>
            {!s.done && <Button asChild variant="outline" size="sm"><Link to={s.to}>{s.go}</Link></Button>}
          </li>
        ))}
      </Rows>
    </Section>
  );
}

const NEED: Resource[] = ["settings", "bots", "tasks", "reminders", "routines", "connections"];
const OFFERS: Resource[] = ["suggestions"]; // not waited for: the rest of the page works without them
export default function Home() {
  useNeed(OFFERS);
  const navigate = useNavigate();
  const { name } = useStore((s) => s.settings);
  const tasks = useStore((s) => s.tasks);
  const bots = useStore((s) => s.bots);
  const waiting = useMemo(() => tasks.filter((t) => t.status === "waiting"), [tasks]);
  const working = useMemo(() => tasks.filter(isWorking), [tasks]);
  const finished = useMemo(() => tasks.filter((t) => t.status === "done" || t.status === "failed").sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 4), [tasks]);
  const telegram = useStore((s) => s.connections).some((c) => c.id === "telegram" && (c.connected || !c.available));
  const isNew = tasks.length === 0;
  const [, tick] = useState(0);
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 60_000); return () => clearInterval(t); }, []);

  const summary = isNew ? "What can Jarvis take off your hands?" : waiting.length ? `${plural(waiting.length, "thing needs", "things need")} your decision.${working.length ? ` ${plural(working.length, "task is", "tasks are")} running.` : ""}` : working.length ? `Nothing needs you. ${plural(working.length, "task is", "tasks are")} running.` : "Nothing needs you. Enjoy it.";

  return (
    <Page
      title="Home" need={NEED}
      header={
        <header className="mb-8">
          <h1 className="text-3xl font-semibold tracking-[-0.028em]">{greeting()}{name && `, ${name.split(" ")[0]}`}</h1>
          <p className="mt-1.5 text-lg text-muted-foreground">{summary}</p>
          <Composer className="mt-6 lg:w-[calc((100%-3rem)*1.75/2.75)]" label="Ask Jarvis, or hand something over" examples={EXAMPLES} onSend={(q) => navigate(`/chat?q=${encodeURIComponent(q)}`)} />
        </header>
      }
      skeleton={<div className="grid gap-10 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]"><div className="space-y-8"><Skeleton className="h-80 rounded-2xl" /><Skeleton className="h-36" /></div><div className="space-y-4"><Skeleton className="h-5 w-32" />{[1, 2, 3, 4].map((n) => <Skeleton key={n} className="h-8" />)}</div></div>}
    >
      {isNew ? <div className="space-y-10"><Suggestions /><FirstSteps /></div> : (
        <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-10">
            {waiting.length > 0 ? <NeedsYou waiting={waiting} /> : (
              <div className="flex items-center gap-3.5 rounded-2xl bg-muted p-6"><CheckCheck className="size-5 text-success" aria-hidden="true" /><p className="text-base"><strong className="font-semibold">You’re all caught up.</strong> <span className="text-muted-foreground">Requests for your OK show up here first.</span></p></div>
            )}
            <Suggestions />
            {working.length > 0 && <Section title="Working on it" action={<Button asChild variant="link" className="px-0"><Link to="/tasks">All tasks</Link></Button>}><Rows>{working.map((t) => <WorkingRow key={t.id} t={t} />)}</Rows></Section>}
            {finished.length > 0 && (
              <Section title="Finished lately" action={working.length === 0 && <Button asChild variant="link" className="px-0"><Link to="/tasks">All tasks</Link></Button>}>
                <Rows>
                  {finished.map((t) => (
                    <li key={t.id}><Link to={`/tasks/${t.id}`} className="flex items-center gap-3.5 px-4 py-3 -outline-offset-2 hover:bg-muted">
                      <BotAvatar bot={botOf(bots, t.bot_id)} size="sm" />
                      <span className="min-w-0 flex-1 truncate font-medium">{t.title}</span>
                      {t.status === "failed" && <TaskBadge status="failed" />}
                      <span className="shrink-0 text-muted-foreground max-sm:hidden">{ago(t.updated_at)}</span>
                    </Link></li>
                  ))}
                </Rows>
              </Section>
            )}
          </div>
          <div className="min-w-0 space-y-10">
            <ComingUp />
            {!telegram && <p className="flex gap-2.5 text-muted-foreground"><Bell className="mt-0.5 size-4 shrink-0" aria-hidden="true" /><span>Get reminders and results on your phone. <Link to="/apps" className="font-medium text-link hover:underline">Connect Telegram</Link></span></p>}
          </div>
        </div>
      )}
    </Page>
  );
}
