import { Ellipsis, Paperclip, Play, Plus, Repeat, TriangleAlert, Users } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { EmptyState, Page, Rows, Section } from "@/components/app/page";
import { RoutineSheet } from "@/components/app/routine-form";
import { BotAvatar } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Switch } from "@/components/ui/switch";
import { botOf, deleteRoutine, pauseRoutine, planNow, refresh, runRoutine, UNDO_TOAST_MS, updateSettings, useStore, type RoutineFields } from "@/data/store";
import type { Resource, Routine } from "@/data/types";
import { agoInline, plural, startText, when } from "@/lib/format";
import { HERE, otherClock } from "@/lib/zone";

const IDEAS: Pick<RoutineFields, "name" | "instructions" | "schedule" | "trigger">[] = [
  { name: "Bills due this week", instructions: "Find bills in my email that are due in the next 7 days. List each one with its amount and date.", schedule: { days: [0], time: "09:00", skip: [] }, trigger: null },
  { name: "Market brief", instructions: "Sum up what moved the Indian markets since yesterday, with a source for each point. Keep it to 8 lines.", schedule: { days: [0, 1, 2, 3, 4], time: "09:30", skip: [] }, trigger: null },
  { name: "Weekend ideas", instructions: "Find three things to do near me this weekend, with times and prices.", schedule: { days: [4], time: "17:00", skip: [] }, trigger: null },
  { name: "Answer order emails", instructions: "Read the email. If it is an order, write a short reply that thanks them and repeats what they ordered. Send it as a reply in the same conversation.", schedule: null, trigger: { kind: "email", from: [], subject: ["order"], words: [] } },
  { name: "Check new leads", instructions: "Read the form answers that were sent. Say whether this sounds like a serious buyer, and why, in at most 3 lines.", schedule: null, trigger: { kind: "webhook" } },
  { name: "Plan my new issue", instructions: "Read the issue. Give me a short plan with the first three steps, and list what is unclear.", schedule: null, trigger: { kind: "linear", watch: "assigned", status: "", team: "", words: [] } },
  { name: "Review pull requests", instructions: "Read the pull request and its diff. List the bugs and risks you find, with the file and line for each. If it looks good, say so in one line.", schedule: null, trigger: { kind: "github", watch: "review_asked", repo: "", branch: "", words: [] } },
  { name: "Price drop", instructions: "Tell me the new price, how much it fell and the link.", schedule: null, trigger: { kind: "page", url: "", watch: "drop", words: [], below: null } },
];
const byItself = (r: Routine) => r.schedule !== null || r.trigger !== null;

const NEED: Resource[] = ["bots", "routines", "settings", "billing"];
export default function Routines() {
  const routines = useStore((s) => s.routines);
  const bots = useStore((s) => s.bots);
  const plan = planNow(useStore((s) => s.billing));
  const zone = useStore((s) => s.settings.timezone);
  const tasks = useStore((s) => s.tasks);
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const given = (useLocation().state as { start?: Partial<RoutineFields> } | null)?.start;
  const [sheet, setSheet] = useState<{ open: boolean; routine?: Routine | null; start?: Partial<RoutineFields> }>({ open: false });
  const active = routines.filter((r) => byItself(r) && !r.paused).length;

  // Other screens can open the form with the details already in.
  useEffect(() => {
    if (!params.has("new")) return;
    const from = tasks.find((t) => t.id === params.get("task"));
    setSheet({ open: true, start: { ...given, ...(from ? { name: from.title.slice(0, 80), instructions: from.request, bot_id: from.bot_id, steps: from.goal ? [] : from.steps.slice(0, 6).map((s) => s.name) } : {}), ...(params.get("bot") ? { bot_id: params.get("bot")! } : {}) } });
    setParams({}, { replace: true });
  }, [params, setParams, tasks, given]);

  const [scheduled, byHand] = useMemo(() => [routines.filter(byItself).sort((a, b) => (a.next_run_at ?? "9").localeCompare(b.next_run_at ?? "9")), routines.filter((r) => !byItself(r))], [routines]);
  const [starting, setStarting] = useState("");
  const run = async (r: Routine) => {
    setStarting(r.id);
    const t = await runRoutine(r);
    setStarting("");
    if (t) toast.success(`“${r.name}” started`, { action: { label: "Watch", onClick: () => navigate(`/tasks/${t.id}`) } });
  };

  const row = (r: Routine) => {
    const bot = botOf(bots, r.bot_id);
    const next = bot.paused || r.paused ? null : r.next_run_at;
    return (
      <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:px-5">
        <BotAvatar bot={bot} />
        <div className="min-w-0 flex-1 basis-60">
          <button className="text-left text-base font-medium hover:underline" onClick={() => setSheet({ open: true, routine: r })}>{r.name}</button>
          <p className="text-muted-foreground">{startText(r) || bot.name}{r.trigger_now && `. Last price: ${r.trigger_now}`}{r.schedule && !r.paused && next && `. Next: ${when(next)}`}{r.paused && ". Paused"}{!r.schedule && r.last_run_at && `. Last run ${agoInline(r.last_run_at)}`}</p>
          {(r.shared || r.files.length > 0) && <p className="flex flex-wrap items-center gap-x-4 text-muted-foreground">{r.shared && <span className="flex items-center gap-1.5"><Users className="size-4" aria-hidden="true" />All bots can use it</span>}{r.files.length > 0 && <span className="flex min-w-0 items-center gap-1.5"><Paperclip className="size-4 shrink-0" aria-hidden="true" /><span className="truncate">{r.files.length === 1 ? r.files[0]!.name : plural(r.files.length, "file")}</span></span>}</p>}
          {r.files.some((f) => f.missing) && <p className="mt-1 flex items-start gap-1.5"><TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />A file it needs was deleted. Edit it to add the file again.</p>}
          {bot.paused && <p className="mt-1 flex items-center gap-1.5"><TriangleAlert className="size-4 text-destructive" aria-hidden="true" /><span>Skipped while <Link to={`/bots/${bot.id}`} className="font-medium text-link hover:underline">{bot.name}</Link> is paused.</span></p>}
          {r.last_error && !bot.paused && <p className="mt-1 flex items-start gap-1.5 [overflow-wrap:anywhere]"><TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />{r.last_error}</p>}
        </div>
        <div className="flex items-center gap-2 max-sm:w-full max-sm:pl-14">
          <Button size="sm" variant="outline" disabled={starting === r.id} onClick={() => void run(r)}><Play />Run now</Button>
          {byItself(r) && <Switch aria-label={`Let “${r.name}” run by itself`} className="mx-2 max-sm:ml-auto" checked={!r.paused} onCheckedChange={(on) => void pauseRoutine(r.id, !on).then((ok) => ok && toast.success(on ? `“${r.name}” is on` : `“${r.name}” is paused`))} />}
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" className="max-sm:last:ml-0" aria-label={`Options for “${r.name}”`}><Ellipsis /></Button></DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => setSheet({ open: true, routine: r })}>Edit</DropdownMenuItem>
              {r.last_task_id && <DropdownMenuItem onSelect={() => navigate(`/tasks/${r.last_task_id}`)}>Open last run</DropdownMenuItem>}
              <DropdownMenuItem variant="destructive" onSelect={() => toast("Routine deleted", { description: r.name, duration: UNDO_TOAST_MS, action: { label: "Undo", onClick: deleteRoutine(r.id) } })}>Delete</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </li>
    );
  };

  return (
    <Page title="Routines" need={NEED} description="Describe a job once and it runs by itself." actions={<Button onClick={() => setSheet({ open: true })}><Plus />New routine</Button>}>
      {routines.length === 0 ? (
        <>
          <EmptyState icon={Repeat} title="What do you check every week?" action={<Button onClick={() => setSheet({ open: true })}><Plus />New routine</Button>}>Bills, news, prices, your inbox. Say what to look for and what starts it, and Jarvis brings you the answer.</EmptyState>
          <Section title="Start from an example" className="mt-10">
            <Rows>{IDEAS.map((i) => <li key={i.name} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4"><div className="min-w-0 flex-1 basis-60"><h3 className="font-medium">{i.name}</h3><p className="text-muted-foreground">{startText(i)}</p></div><Button size="sm" variant="outline" onClick={() => setSheet({ open: true, start: i })}>Use this</Button></li>)}</Rows>
          </Section>
        </>
      ) : (
        <div className="space-y-10">
          {scheduled.some((r) => r.schedule) && otherClock(zone) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-attention-soft p-5"><div className="min-w-0 flex-1 basis-64"><h2 className="text-base font-semibold">Check your time zone</h2><p>Routines run on {zone.replace(/_/g, " ")} time, but this device is on {HERE.replace(/_/g, " ")} time.</p></div><Button variant="outline" onClick={() => void updateSettings({ timezone: HERE }).then((ok) => { if (ok) { void refresh("routines"); toast.success("Routines now follow this device’s time"); } })}>Use this device’s time</Button></div>
          )}
          {scheduled.length > 0 && <Section title="Runs by itself" action={plan && <p className="text-muted-foreground">{active} of {plural(plan.routines, "routine")} on the {plan.name} plan</p>}><Rows>{scheduled.map(row)}</Rows></Section>}
          {byHand.length > 0 && <Section title="Started by you"><Rows>{byHand.map(row)}</Rows></Section>}
        </div>
      )}
      <RoutineSheet {...sheet} onOpenChange={(open) => setSheet((s) => ({ ...s, open }))} />
    </Page>
  );
}
