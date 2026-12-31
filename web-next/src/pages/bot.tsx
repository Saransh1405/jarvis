import { Bot as BotIcon, MessageSquare, Pause, Play, Plus, Sparkle, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { BotFieldset, botNow, RuleList, SpendBar } from "@/components/app/bot-form";
import { useConfirm } from "@/components/app/confirm";
import { useNewTask } from "@/components/app/new-task";
import { EmptyState, Page, Rows, Section } from "@/components/app/page";
import { RoutineSheet } from "@/components/app/routine-form";
import { RoutineTry } from "@/components/app/routine-try";
import { BotAvatar, TaskBadge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { deleteBot, deleteFinding, loadFindings, overLimit, updateBot, useStore, type BotFields } from "@/data/store";
import type { Bot, Resource, Routine } from "@/data/types";
import { ago } from "@/lib/format";

const NEED: Resource[] = ["bots", "tasks", "routines"];
export default function BotPage() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const bot = useStore((s) => s.bots).find((b) => b.id === id);
  const allTasks = useStore((s) => s.tasks);
  const trying = useStore((s) => s.routines).some((r) => r.bot_id === id && isOff(r));
  const newTask = useNewTask();
  const back = { to: "/bots", label: "Bots" };
  const loaded = useStore((s) => s.loads.bots?.ready);
  if (!bot && !loaded) return <Page title="Bot" back={back} need={NEED} header={<></>}>{null}</Page>;
  if (!bot) return <Page title="Bot not found" back={back}><EmptyState icon={BotIcon} title="This bot isn’t here any more" action={<Button asChild><Link to="/bots">See your bots</Link></Button>}>It may have been deleted, or the link is wrong.</EmptyState></Page>;
  const now = botNow(bot, allTasks, overLimit(bot));
  const tab = ["overview", "rules", "settings"].includes(params.get("tab") ?? "") ? params.get("tab")! : "overview";

  return (
    <Page
      title={bot.name} need={NEED} back={back}
      header={
        <header className="mb-7 flex flex-wrap items-start gap-x-5 gap-y-4">
          <BotAvatar bot={bot} size="lg" />
          <div className="min-w-0 flex-1 basis-64"><h1 className="text-2xl font-semibold tracking-[-0.022em]">{bot.name}</h1><p className="mt-0.5 max-w-[60ch] text-base text-muted-foreground">{bot.job || (bot.is_main ? "Your main assistant. It handles anything you haven’t given to another bot." : "")}</p></div>
          <div className="flex flex-wrap gap-2">
            {!bot.is_main && <Button variant={bot.paused ? "default" : "outline"} onClick={() => { const was = bot.paused; void updateBot(bot.id, { paused: !was }).then((ok) => ok && toast.success(was ? `${bot.name} is running again` : `${bot.name} is paused`)); }}>{bot.paused ? <><Play />Start again</> : <><Pause />Pause</>}</Button>}
            <Button variant="outline" asChild><Link to={bot.is_main ? "/chat" : `/chat?bot=${bot.id}`}><MessageSquare />Chat</Link></Button>
            {!bot.paused && <Button variant={trying ? "outline" : "default"} onClick={() => newTask({ bot: bot.id })}><Plus />Give it a task</Button>}
          </div>
        </header>
      }
    >
      <Tabs value={tab} onValueChange={(t) => setParams(t === "overview" ? {} : { tab: t }, { replace: true })} className="gap-7">
        <TabsList><TabsTrigger value="overview">Overview</TabsTrigger><TabsTrigger value="rules">What it may do</TabsTrigger><TabsTrigger value="settings">Settings</TabsTrigger></TabsList>
        <TabsContent value="overview"><Overview bot={bot} now={now.text} /></TabsContent>
        <TabsContent value="rules" className="max-w-3xl">
          <p className="mb-5 max-w-[62ch] text-base text-muted-foreground">Choose what {bot.name} does by itself, what it checks with you first, and what it must never do. When it sends or changes something by itself, a second check compares that with what you asked, and asks you if they don’t match. Changes save straight away.</p>
          <RuleList name={bot.id} rules={bot.rules} onChange={(rid, c) => void updateBot(bot.id, { rules: { [rid]: c } }).then((ok) => ok && toast.success("Rule saved", { description: `${bot.rules.find((r) => r.id === rid)!.label}: ${c === "allow" ? "by itself" : c === "ask" ? "ask me" : "never"}`, id: "rule" }))} />
        </TabsContent>
        <TabsContent value="settings" className="max-w-2xl"><BotSettings key={bot.id} bot={bot} /></TabsContent>
      </Tabs>
    </Page>
  );
}

/** Not turned on yet, so trying it is the next thing to do here. */
const isOff = (r: Routine) => (r.schedule !== null || r.trigger !== null) && r.paused;
const siteOf = (url: string) => { try { return new URL(url).hostname; } catch { return "its page"; } };
function Overview({ bot, now }: { bot: Bot; now: string }) {
  const tasks = useStore((s) => s.tasks).filter((t) => t.bot_id === bot.id);
  const routines = useStore((s) => s.routines).filter((r) => r.bot_id === bot.id);
  const findings = useStore((s) => s.findings)[bot.id] ?? [];
  useEffect(() => { loadFindings(bot.id).catch(() => {}); }, [bot.id]); // extra detail, so the page works without it
  const newTask = useNewTask();
  const lead = routines.find(isOff)?.id;
  const shared = useStore((s) => s.routines).filter((r) => r.shared && r.bot_id !== bot.id && !routines.some((own) => own.name.toLowerCase() === r.name.toLowerCase()));
  const [edit, setEdit] = useState<{ open: boolean; routine?: Routine }>({ open: false });
  return (
    <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
      <div className="min-w-0 space-y-10">
        <Section title="Routines" note={routines.length ? "Each try counts as one of your tasks for the day, and each change as one message." : undefined} action={<Button asChild variant="link" className="px-0"><Link to={`/routines?new=1&bot=${bot.id}`}>Add</Link></Button>}>
          {routines.length === 0 ? <p className="text-muted-foreground">None. Add one and {bot.name} works by itself.</p> : <div className="space-y-4">{routines.map((r) => <RoutineTry key={r.id} routine={r} bot={bot} lead={r.id === lead} onEdit={() => setEdit({ open: true, routine: r })} />)}</div>}
          {shared.length > 0 && <p className="mt-4 text-muted-foreground [overflow-wrap:anywhere]">Shared by your other bots: {shared.map((r) => r.name).join(", ")}. Ask {bot.name} for one by name. It uses its own permissions.</p>}
        </Section>
        <Section title="Tasks" action={tasks.length > 5 && <Button asChild variant="link" className="px-0"><Link to={`/tasks?bot=${bot.id}`}>All {tasks.length}</Link></Button>}>
          {tasks.length === 0 ? <EmptyState icon={Sparkle} title={`${bot.name} hasn’t done anything yet`} action={!bot.paused && <Button variant="outline" onClick={() => newTask({ bot: bot.id })}>Give it a task</Button>}>Its tasks and their results will show up here.</EmptyState> : (
            <Rows>{tasks.slice(0, 5).map((t) => <li key={t.id}><Link to={`/tasks/${t.id}`} className="flex items-center gap-4 p-4 -outline-offset-2 hover:bg-muted"><span className="min-w-0 flex-1"><span className="block truncate font-medium">{t.title}</span><span className="text-muted-foreground">{ago(t.updated_at)}</span></span><TaskBadge status={t.status} watching={t.watching} /></Link></li>)}</Rows>
          )}
        </Section>
        {findings.length > 0 && (
          <Section title="What it found" note="It remembers these, so it doesn’t report the same thing twice.">
            <Rows>{findings.map((f) => (
              <li key={f.id} className="flex items-start gap-3 p-4">
                <div className="min-w-0 flex-1"><p>{f.text}</p><p className="mt-0.5 text-muted-foreground">{f.url && <><a href={f.url} target="_blank" rel="noopener noreferrer" className="font-medium text-link hover:underline">{siteOf(f.url)}</a>, </>}{ago(f.created_at)}</p></div>
                <Button size="icon-sm" variant="ghost" aria-label={`Remove “${f.text}”`} onClick={() => void deleteFinding(bot.id, f.id).then((ok) => ok && toast.success("Removed", { description: "It may report this again." }))}><X /></Button>
              </li>
            ))}</Rows>
          </Section>
        )}
      </div>
      <div className="min-w-0 space-y-9">
        <Section title="Now"><p className="mb-4">{now}</p><SpendBar bot={bot} /></Section>
        <Section title="Memory"><p className="text-muted-foreground">What it saves from its own chats stays with it. <Link to={`/memory?bot=${bot.id}`} className="font-medium text-link hover:underline">See memory</Link></p></Section>
      </div>
      <RoutineSheet {...edit} onOpenChange={(open) => setEdit((x) => ({ ...x, open }))} />
    </div>
  );
}

function BotSettings({ bot }: { bot: Bot }) {
  const from: BotFields = { name: bot.name, job: bot.job, color: bot.color, daily_limit_inr: bot.daily_limit_inr, run_limit_inr: bot.run_limit_inr };
  const [f, setF] = useState(from);
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const confirm = useConfirm();
  const changed = JSON.stringify(f) !== JSON.stringify(from);
  return (
    <div className="space-y-12">
      <form noValidate onSubmit={(e) => { e.preventDefault(); if (!f.name.trim()) return setError("Give the bot a name."); void updateBot(bot.id, { ...f, name: f.name.trim(), job: f.job.trim() }).then((ok) => ok && toast.success("Changes saved")); }}>
        <BotFieldset value={f} onChange={(v) => { setF(v); setError(""); }} error={error} />
        <div className="mt-7 flex gap-2"><Button type="submit" disabled={!changed}>Save changes</Button>{changed && <Button type="button" variant="ghost" onClick={() => setF(from)}>Discard</Button>}</div>
      </form>
      {!bot.is_main && (
        <Section title="Delete this bot" note="Its chats, memories, tasks and routines go with it. Routines that all your bots can use stay, but stop running by themselves.">
          <Button variant="outline" className="text-destructive" onClick={() => confirm.ask({ title: `Delete ${bot.name}?`, body: "All its chats, memories, tasks and routines are deleted too, except routines that all your bots can use. Those stop running by themselves. This can’t be undone.", yes: "Delete bot", no: "Keep it", type: bot.name, onYes: () => void deleteBot(bot.id).then((ok) => { if (ok) { navigate("/bots"); toast.success(`${bot.name} is deleted`); } }) })}>Delete {bot.name}</Button>
        </Section>
      )}
      {confirm.dialog}
    </div>
  );
}
