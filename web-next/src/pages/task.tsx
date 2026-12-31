import { Check, Clock, Copy, Download, Ellipsis, Globe, Link2, ListX, RotateCcw, Square, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { FileChips } from "@/components/app/file-chips";
import { askWords, TaskAsk } from "@/components/app/ask-card";
import { useConfirm } from "@/components/app/confirm";
import { useStartTask } from "@/components/app/new-task";
import { EmptyState, ListSkeleton, LoadError, Page, Section } from "@/components/app/page";
import { ReportChips } from "@/components/app/report-chips";
import { RichText } from "@/components/app/rich-text";
import { BotAvatar, StepIcon, TaskBadge } from "@/components/app/status";
import { TaskNotes } from "@/components/app/task-notes";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { botOf, findTask, isOver, isWorking, retryTask, stopTask, useFollowTask, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import { download, fileName } from "@/lib/download";
import { agoInline, inr, when } from "@/lib/format";
import { cn } from "@/lib/utils";

const NEED: Resource[] = ["bots", "tasks", "routines"];
const STOPPED = { budget: "It reached its spending limit, so this is what it had by then.", actions: "It used all the actions one task may take, so this is what it had by then.", stuck: "It stopped finding anything new, so this is what it has." };

export default function TaskPage() {
  const { id = "" } = useParams();
  const t = useStore((s) => s.tasks).find((x) => x.id === id);
  const bots = useStore((s) => s.bots);
  const routine = useStore((s) => s.routines).find((r) => r.id === t?.routine_id);
  const navigate = useNavigate();
  const start = useStartTask();
  const confirm = useConfirm();
  const back = { to: "/tasks", label: "Tasks" };

  useFollowTask(id, t ? isWorking(t) : false);

  // A link can point at a task older than the ones already loaded.
  const loaded = useStore((s) => s.loads.tasks?.ready);
  const missing = !t && Boolean(loaded);
  const [lookup, setLookup] = useState("");
  const [tries, setTries] = useState(0);
  useEffect(() => {
    if (!missing) return;
    let left = false;
    setLookup("");
    void findTask(id).then((r) => !left && setLookup(r));
    return () => { left = true; };
  }, [id, missing, tries]);

  if (!t && (!loaded || lookup !== "gone")) return <Page title="Task" back={back} need={NEED} header={<></>}>{lookup && lookup !== "found" ? <LoadError what="This task" why={lookup} retry={() => setTries((n) => n + 1)} /> : <ListSkeleton />}</Page>;
  if (!t) return <Page title="Task not found" back={back}><EmptyState icon={ListX} title="This task isn’t here any more" action={<Button asChild><Link to="/tasks">See all tasks</Link></Button>}>The link may be wrong, or it belongs to another account.</EmptyState></Page>;

  const bot = botOf(bots, t.bot_id);
  const active = !isOver(t);
  const helper = t.status === "watching" ? t.helpers.find((h) => !isOver(h)) : undefined;
  const usesBrowser = active && t.sources.includes("Its browser");
  const stop = () => confirm.ask({ title: "Stop this task?", body: "Anything already sent or booked stays that way. You can start it again later.", yes: "Stop task", no: "Keep going", onYes: () => void stopTask(t.id).then((ok) => ok && toast.success("Task stopped")) });
  const again = () => void start(t.request, t.bot_id).then((next) => next && navigate(`/tasks/${next}`));

  return (
    <Page
      title={t.title} need={NEED} back={back}
      header={
        <header className="mb-8 flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
          <div className="min-w-0 flex-1 basis-80">
            <h1 className="text-2xl font-semibold tracking-[-0.022em]">{t.title}</h1>
            <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2 text-muted-foreground"><TaskBadge status={t.status} watching={t.watching} /><Link to={`/bots/${bot.id}`} className="flex items-center gap-2 hover:text-foreground"><BotAvatar bot={bot} size="sm" />{bot.name}</Link><span>Started {agoInline(t.created_at)}</span></div>
          </div>
          <div className="flex gap-2">
            {active ? <Button variant="outline" onClick={stop}><Square />Stop</Button> : t.input && t.status !== "failed" ? null : t.status === "done" ? <Button variant="outline" onClick={again}><RotateCcw />Run again</Button> : t.status === "failed" ? <Button onClick={() => void retryTask(t.id).then((ok) => ok && toast.success("Trying again from where it stopped"))}><RotateCcw />Try again</Button> : <Button variant="outline" onClick={again}><RotateCcw />Start again</Button>}
            <DropdownMenu>
              <DropdownMenuTrigger asChild><Button variant="outline" size="icon" aria-label="More for this task"><Ellipsis /></Button></DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={() => navigate(`/routines?new=1&task=${t.id}`)}>Make this a routine</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => void navigator.clipboard.writeText(location.href).then(() => toast.success("Link copied"), () => toast.error("Your browser blocked copying"))}>Copy link</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>
      }
    >
      <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-10">
          {t.pending_action && (
            <section className="rounded-2xl bg-attention-soft p-3 sm:p-4">
              <h2 className="px-2 pt-1 pb-3.5 text-lg font-semibold tracking-[-0.012em]">{askWords(t.pending_action).title}</h2>
              <TaskAsk task={t} botName={bot.name} />
            </section>
          )}
          {t.status === "failed" && (
            <div role="alert" className="flex gap-3.5 rounded-xl bg-destructive-soft p-5"><TriangleAlert className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden="true" /><div><h2 className="text-base font-semibold">{t.error ?? "Something went wrong"}</h2><p className="mt-0.5">The finished steps are kept. Trying again starts from the step that failed.</p></div></div>
          )}
          {t.watching && (
            <div className="flex gap-3.5 rounded-xl bg-muted p-5"><Clock className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-hidden="true" /><div><h2 className="text-base font-semibold">Waiting for {t.watching.senders.join(" or ")} to reply</h2><p className="mt-0.5 text-muted-foreground">Jarvis carries on as soon as the email arrives. It stops waiting {when(t.watching.until).replace(/^(Today|Tomorrow)/, (d) => d.toLowerCase())}.</p></div></div>
          )}
          {helper && (
            <div className={cn("flex gap-3.5 rounded-xl p-5", helper.status === "waiting" ? "bg-attention-soft" : "bg-muted")}><BotAvatar bot={botOf(bots, helper.bot_id)} size="sm" /><div><h2 className="text-base font-semibold">{helper.status === "waiting" ? `${botOf(bots, helper.bot_id).name} needs you` : `Waiting for ${botOf(bots, helper.bot_id).name}`}</h2><p className="mt-0.5 text-muted-foreground">{bot.name} carries on with the answer when it comes. <Link to={`/tasks/${helper.id}`} className="font-medium text-link hover:underline">{helper.status === "waiting" ? "Answer it" : "See what it’s doing"}</Link></p></div></div>
          )}
          {!!t.reports?.length && <Section title="Live report"><ReportChips reports={t.reports} /></Section>}
          {!!t.files?.length && <Section title="Files"><FileChips files={t.files} show label="Files made for you" /></Section>}
          {t.result && (
            <Section title={t.status === "done" ? "Result" : "What it has so far"} action={<span className="flex"><Button size="sm" variant="ghost" onClick={() => { download(fileName(t.title), t.result!, "text/markdown"); toast.success("Result downloaded"); }}><Download />Download</Button><Button size="sm" variant="ghost" onClick={() => void navigator.clipboard.writeText(t.result!).then(() => toast.success("Result copied"), () => toast.error("Your browser blocked copying"))}><Copy />Copy</Button></span>}>
              <RichText text={t.result!} className="max-w-[68ch] text-base" />
              {t.goal?.stopped && <p className="mt-4 text-muted-foreground">{STOPPED[t.goal.stopped]}</p>}
            </Section>
          )}
          <Section title={t.goal ? "What it did" : "Steps"} action={usesBrowser && <Button asChild size="sm" variant="outline"><Link to="/browser"><Globe />Watch the browser</Link></Button>}>
            {t.steps.length === 0 && (active ? <AnimatedShinyText role="status">{t.status === "queued" ? "Starting" : t.goal ? "Choosing where to start" : "Planning the steps"}</AnimatedShinyText> : <p className="text-muted-foreground">It stopped before the first step.</p>)}
            <ol className="relative">
              {t.steps.map((s, i) => (
                <li key={s.id} className="relative flex gap-3.5 pb-5 last:pb-0" aria-current={s.status === "running" ? "step" : undefined}>
                  {i < t.steps.length - 1 && <span aria-hidden="true" className="absolute top-7 bottom-1 left-3 w-px -translate-x-1/2 bg-border"><motion.span className="block w-full origin-top bg-success" style={{ height: "100%" }} initial={false} animate={{ scaleY: s.status === "done" ? 1 : 0 }} transition={{ duration: 0.4 }} /></span>}
                  <StepIcon status={helper && s.status === "waiting" ? "running" : s.status} />
                  <div className="flex min-w-0 flex-1 items-baseline justify-between gap-4 pt-px">
                    {s.status === "running" ? <AnimatedShinyText className="font-medium [overflow-wrap:anywhere]">{s.name}</AnimatedShinyText> : <span className={cn("[overflow-wrap:anywhere]", s.status === "waiting" && "font-medium", (s.status === "pending" || s.status === "skipped") && "text-muted-foreground", s.status === "skipped" && "line-through")}>{s.name}</span>}
                    {s.status === "done" && s.cost_inr > 0 && <span className="tnum shrink-0 text-muted-foreground">{inr(s.cost_inr)}</span>}
                  </div>
                </li>
              ))}
            </ol>
          </Section>
          <TaskNotes task={t} />
        </div>

        <div className="min-w-0 space-y-8">
          <Section title={t.parent_id ? "It was asked to" : "You asked"}><p className="[overflow-wrap:anywhere]">{t.request}</p>{routine && <p className="mt-2 text-muted-foreground">{t.scheduled ? "Started by your routine" : "Started from your routine"} <Link to="/routines" className="font-medium text-link hover:underline">{routine.name}</Link>.</p>}{t.parent_id && <p className="mt-2 text-muted-foreground">Another bot gave it this work. <Link to={`/tasks/${t.parent_id}`} className="font-medium text-link hover:underline">See that task</Link></p>}</Section>
          {t.helpers.length > 0 && <Section title="Helped by"><ul className="space-y-3">{t.helpers.map((h) => <li key={h.id} className="flex gap-2.5"><BotAvatar bot={botOf(bots, h.bot_id)} size="sm" /><div className="min-w-0 flex-1"><Link to={`/tasks/${h.id}`} className="font-medium text-link [overflow-wrap:anywhere] hover:underline">{h.title}</Link><div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground"><span>{botOf(bots, h.bot_id).name}</span><TaskBadge status={h.status} />{h.cost_inr > 0 && <span className="tnum">{inr(h.cost_inr)}</span>}</div></div></li>)}</ul></Section>}
          {t.input && <Section title="What started it"><p className="max-h-80 overflow-y-auto rounded-lg bg-muted p-4 whitespace-pre-wrap [overflow-wrap:anywhere]" tabIndex={0} role="region" aria-label="What started it">{t.input}</p></Section>}
          {t.goal && <Section title="Finished when"><ul className="space-y-2">{t.goal.done_when.map((g) => <li key={g} className="flex gap-2.5"><Check className={cn("mt-0.5 size-4 shrink-0", t.status === "done" ? "text-success" : "text-input")} aria-label={t.status === "done" ? "Met" : "Not met yet"} />{g}</li>)}</ul></Section>}
          {t.sources.length > 0 && <Section title="What it used"><ul className="space-y-2">{t.sources.map((s) => <li key={s} className="flex gap-2.5 [overflow-wrap:anywhere]"><Link2 className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />{s}</li>)}</ul></Section>}
          <Section title="Cost">
            <p className="tnum text-xl font-semibold">{inr(t.cost_inr)}</p>
            {t.helpers.some((h) => isOver(h) && h.cost_inr > 0) && <p className="text-muted-foreground">This includes what the other bots spent.</p>}
            <p className="text-muted-foreground">{t.goal ? `It may spend up to ${inr(t.goal.limit_inr)}, then it stops and gives you what it has.` : `${bot.name} may spend up to ${inr(bot.run_limit_inr)} on one task.`} <Link to={`/bots/${bot.id}?tab=settings`} className="font-medium text-link hover:underline">Change limit</Link></p>
          </Section>
        </div>
      </div>
      {confirm.dialog}
    </Page>
  );
}
