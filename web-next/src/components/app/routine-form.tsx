import { ChevronDown, Loader, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { MAIN, saveRoutine, useStore, type RoutineFields } from "@/data/store";
import type { EmailTrigger, GitHubTrigger, LinearTrigger, NotionTrigger, PageTrigger, Routine, Schedule, Trigger } from "@/data/types";
import { findDaysOff } from "@/lib/api";
import { useAttachments } from "@/lib/attachments";
import { DAY_NAMES, nextRun, shortDate, when } from "@/lib/format";
import { otherClock } from "@/lib/zone";
import { cn } from "@/lib/utils";
import { Field, Pick } from "./field";
import { RoutineAddress } from "./routine-address";
import { SkillFiles } from "./skill-files";

const PRESETS = [["Every day", [0, 1, 2, 3, 4, 5, 6]], ["Weekdays", [0, 1, 2, 3, 4]], ["Weekends", [5, 6]]] as const;

export function DayPicker({ days, onChange }: { days: number[]; onChange: (d: number[]) => void }) {
  return (
    <div>
      <div role="group" aria-label="Days" className="grid grid-cols-7 gap-1.5">
        {DAY_NAMES.map((d, i) => <button key={d} type="button" aria-label={d} aria-pressed={days.includes(i)} onClick={() => onChange(days.includes(i) ? days.filter((x) => x !== i) : [...days, i].sort())} className={cn("h-10 rounded-md border border-input/45 bg-card font-medium hover:bg-accent", days.includes(i) && "border-primary bg-primary text-primary-foreground hover:bg-primary-hover")}>{d.slice(0, 2)}</button>)}
      </div>
      <div className="mt-2 flex gap-1">{PRESETS.map(([label, set]) => <Button key={label} type="button" size="xs" variant="ghost" className="h-7 text-muted-foreground" onClick={() => onChange([...set])}>{label}</Button>)}</div>
    </div>
  );
}

type Props = { open: boolean; onOpenChange: (o: boolean) => void; routine?: Routine | null; start?: Partial<RoutineFields> };
/** Create or change a routine, in a side panel so the list stays in view. */
export function RoutineSheet({ open, onOpenChange, routine, start }: Props) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="gap-0 sm:max-w-lg">
        <SheetHeader className="border-b px-6 py-5"><SheetTitle className="text-lg">{routine ? "Edit routine" : "New routine"}</SheetTitle><SheetDescription>Say what to do and what starts it. It still asks before it sends or buys anything.</SheetDescription></SheetHeader>
        <Form key={routine?.id ?? "new"} routine={routine} start={start} close={() => onOpenChange(false)} />
      </SheetContent>
    </Sheet>
  );
}

function Form({ routine, start, close }: { routine?: Routine | null; start?: Partial<RoutineFields>; close: () => void }) {
  const bots = useStore((s) => s.bots);
  const [f, setF] = useState<RoutineFields>({ name: "", instructions: "", steps: [], bot_id: MAIN, schedule: WEEKDAYS, trigger: null, ...start, ...(routine ? { name: routine.name, instructions: routine.instructions, steps: routine.steps, bot_id: routine.bot_id, schedule: routine.schedule, trigger: routine.trigger } : {}) });
  const [tried, setTried] = useState(false);
  const [steps, setSteps] = useState(f.steps.join("\n"));
  const [busy, setBusy] = useState(false);
  const [shared, setShared] = useState(routine?.shared ?? false);
  const [kept, setKept] = useState(routine?.files ?? []);
  const uploads = useAttachments(true, kept.length);
  const [madeId, setMadeId] = useState(""); // saved, and its address still has to be handed over
  const made = useStore((s) => s.routines).find((r) => r.id === madeId);
  const zone = useStore((s) => s.settings.timezone);
  const elsewhere = otherClock(zone);
  const stepList = steps.split("\n").map((x) => x.trim()).filter(Boolean);
  const s = f.schedule;
  const errors = { name: f.name.trim() ? "" : "Give it a name.", instructions: f.instructions.trim() ? "" : "Say what it should do.", when: whenProblem(f), steps: stepList.length > 6 ? "Use at most 6 steps." : "", files: uploads.items.some((a) => a.error) ? "Take out the file that didn’t upload, or add it again." : "" };
  // Only this device's clock is known here, so say nothing about the next run when routines follow another one.
  const next = s && s.days.length && !elsewhere ? nextRun(s) : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (uploads.uploading || Object.values(errors).some(Boolean)) return;
    setBusy(true);
    const ok = await saveRoutine({ ...f, shared, files: [...kept, ...uploads.ready].map((x) => x.id), name: f.name.trim(), instructions: f.instructions.trim(), steps: stepList }, routine?.id);
    setBusy(false);
    if (!ok) return;
    if (f.trigger?.kind === "webhook" && routine?.trigger?.kind !== "webhook") return setMadeId(ok);
    toast.success(routine ? "Routine saved" : "Routine created", { description: next ? `Next run: ${when(next)}` : s ? undefined : f.trigger ? SAVED[f.trigger.kind] : "Start it yourself whenever you need it." });
    close();
  }
  if (made)
    return (
      <>
        <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-6">
          <div role="status"><h3 className="text-base font-semibold">“{made.name}” is ready</h3><p className="text-muted-foreground">One thing left: connect the app that starts it.</p></div>
          <RoutineAddress routine={made} />
        </div>
        <SheetFooter className="flex-row justify-end border-t px-6 py-4"><Button type="button" variant="outline" onClick={close}>Done</Button></SheetFooter>
      </>
    );
  return (
    <form onSubmit={submit} noValidate className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-6">
        <Field label="Name" error={tried ? errors.name : ""}>{(p) => <Input {...p} autoFocus maxLength={80} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Bills due this week" />}</Field>
        <Field label="What to do" error={tried ? errors.instructions : ""} hint="Write it as you’d explain it to a person.">{(p) => <Textarea {...p} rows={4} className="min-h-28" maxLength={4000} value={f.instructions} onChange={(e) => setF({ ...f, instructions: e.target.value })} placeholder="Find bills in my email that are due in the next 7 days. List each one with its amount and date." />}</Field>
        {bots.length > 1 && !routine && <Field label="Who does it">{(p) => <Pick {...p} className="w-full" value={f.bot_id} onChange={(bot_id) => setF({ ...f, bot_id })} options={bots.map((b) => [b.id, b.name] as const)} />}</Field>}
        <SkillFiles kept={kept} onKept={setKept} uploads={uploads} />
        {tried && errors.files && <p role="alert" className="text-destructive">{errors.files}</p>}
        {(bots.length > 1 || shared) && (
          <div className="flex items-start justify-between gap-4">
            <div><label htmlFor="shared" className="font-medium">All my bots can use it</label><p className="text-xs text-muted-foreground">Ask any bot for it by name. Each one keeps its own permissions, and can read the files above.</p></div>
            <Switch id="shared" checked={shared} onCheckedChange={setShared} />
          </div>
        )}
        <div className="space-y-6 border-t pt-6"><WhenFields value={f} onChange={(w) => setF({ ...f, ...w })} error={tried ? errors.when : ""} />{f.trigger?.kind === "webhook" && (routine?.trigger?.kind === "webhook" ? <RoutineAddress routine={routine} /> : <p className="text-muted-foreground">You get the address after you save.</p>)}</div>
        <details className="group border-t pt-5" open={f.steps.length > 0 || undefined}>
          <summary className="flex cursor-pointer list-none items-center justify-between rounded-sm font-medium [&::-webkit-details-marker]:hidden">Steps, if you want to set them yourself<ChevronDown className="size-4 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" /></summary>
          <Field label="One step per line, up to 6" className="mt-4" error={errors.steps} hint="With steps, a run skips the planning and costs less.">{(p) => <Textarea {...p} rows={3} value={steps} placeholder={"Read unread email\nWrite the summary"} onChange={(e) => setSteps(e.target.value)} />}</Field>
        </details>
      </div>
      <SheetFooter className="flex-row items-center border-t px-6 py-4"><p className="mr-auto text-muted-foreground" aria-live="polite">{next ? `Next run: ${when(next)}` : s || f.trigger ? "" : "Runs when you start it"}</p><Button type="button" variant="outline" onClick={close}>Cancel</Button><Button type="submit" disabled={busy || uploads.uploading}>{busy && <Loader className="animate-spin" />}{uploads.uploading ? "Uploading…" : routine ? "Save" : "Create"}</Button></SheetFooter>
    </form>
  );
}

const WEEKDAYS: Schedule = { days: [0, 1, 2, 3, 4], time: "09:00", skip: [] };
const EMPTY: Record<Trigger["kind"], Trigger> = {
  email: { kind: "email", from: [], subject: [], words: [] },
  page: { kind: "page", url: "", watch: "new", words: [], below: null },
  webhook: { kind: "webhook" },
  github: { kind: "github", watch: "pull", repo: "", branch: "", words: [] },
  linear: { kind: "linear", watch: "new", status: "", team: "", words: [] },
  notion: { kind: "notion", watch: "new", url: "" },
};
const SAVED: Record<Trigger["kind"], string> = {
  email: "It looks for new emails every minute.",
  page: "It looks at the page every 15 minutes.",
  webhook: "It starts when its address is called.",
  github: "It starts about a minute after GitHub reports something.",
  linear: "It looks in Linear every 2 minutes.",
  notion: "It looks in Notion every 2 minutes.",
};
const NOTION_LINK = /^(https?:\/\/)?([\w-]+\.)*notion\.(so|com|site)\/\S*[0-9a-f]{4}-?[0-9a-f]{12}/i;
const REPO = /^((https?:\/\/)?(www\.)?github\.com\/)?[a-z0-9][a-z0-9-]{0,38}\/[\w.-]{1,100}(\/.*)?$/i;
const SENDER = /^(?:[^@\s]+@)?[\w-]+(?:\.[\w-]+)+$/;
type When = { schedule: Schedule | null; trigger: Trigger | null };

/** What is still wrong with it, or "". */
export function whenProblem({ schedule, trigger }: When): string {
  if (schedule) return schedule.days.length ? "" : "Pick at least one day.";
  if (!trigger) return "";
  if (trigger.kind === "page") return !trigger.url.trim() ? "Give the address of the page." : /^(https?:\/\/)?[^\s/]+\.[^\s/]+(\/\S*)?$/i.test(trigger.url.trim()) ? "" : "That isn’t a web address. Copy the whole address from your browser.";
  if (trigger.kind === "webhook") return "";
  if (trigger.kind === "github") return !trigger.repo.trim() || REPO.test(trigger.repo.trim()) ? "" : "Write it as owner/name, such as acme/web.";
  if (trigger.kind === "linear") return trigger.watch === "status" && !trigger.status.trim() ? "Say which status." : "";
  if (trigger.kind === "notion") return !trigger.url.trim() ? "Paste its link." : NOTION_LINK.test(trigger.url.trim()) ? "" : "That isn’t a link to a page or database in Notion.";
  const wrong = trigger.from.find((s) => !SENDER.test(s.replace(/^@/, "")));
  if (wrong) return `“${wrong}” isn’t an email address or a domain.`;
  return trigger.from.length + trigger.subject.length + trigger.words.length ? "" : "Fill in at least one of these three.";
}

/** What starts it: the clock, an email, a web page, GitHub, Linear, Notion, another app, or only you. */
export function WhenFields({ value, onChange, error, holidays }: { value: When; onChange: (w: When) => void; error?: string; holidays?: string }) {
  const { schedule, trigger } = value;
  return (
    <>
      <Field label="What starts it">{(p) => (
        <Pick {...p} className="w-full" value={schedule ? "time" : (trigger?.kind ?? "hand")} onChange={(v) => onChange({ schedule: v === "time" ? WEEKDAYS : null, trigger: v === "time" || v === "hand" ? null : EMPTY[v as Trigger["kind"]] })}
          options={[["time", "A set time"], ["email", "An email arrives"], ["page", "A web page or price changes"], ["github", "Something on GitHub"], ["linear", "An issue in Linear"], ["notion", "Something in Notion"], ["webhook", "Another app calls it"], ["hand", "Only you"]]} />
      )}</Field>
      {schedule && <ScheduleFields value={schedule} onChange={(s) => onChange({ schedule: s, trigger: null })} error={error} holidays={holidays} />}
      {trigger?.kind === "page" && <PageFields value={trigger} onChange={(t) => onChange({ schedule: null, trigger: t })} error={error} />}
      {trigger?.kind === "webhook" && <p className="text-muted-foreground">For any app or website that can send a webhook, such as a shop, a form, Sentry or Zapier. The bot is shown what was sent, and works on up to 10 an hour. Each counts as one of your tasks for the day.</p>}
      {trigger?.kind === "github" && <GitHubFields value={trigger} onChange={(t) => onChange({ schedule: null, trigger: t })} error={error} />}
      {trigger?.kind === "linear" && <LinearFields value={trigger} onChange={(t) => onChange({ schedule: null, trigger: t })} error={error} />}
      {trigger?.kind === "notion" && <NotionFields value={trigger} onChange={(t) => onChange({ schedule: null, trigger: t })} error={error} />}
      {trigger?.kind === "email" && <EmailFields value={trigger} onChange={(t) => onChange({ schedule: null, trigger: t })} error={error} />}
    </>
  );
}

function PageFields({ value: t, onChange, error }: { value: PageTrigger; onChange: (t: PageTrigger) => void; error?: string }) {
  return (
    <>
      <Field label="Web address" error={error} hint="Public pages only. Jarvis can’t sign in to watch one.">{(p) => <Input {...p} inputMode="url" autoCapitalize="none" autoCorrect="off" value={t.url} placeholder="https://example.com/laptop" onChange={(e) => onChange({ ...t, url: e.target.value })} />}</Field>
      <Field label="Start when">{(p) => (
        <Pick {...p} className="w-full" value={t.watch} onChange={(v) => onChange({ ...t, watch: v as PageTrigger["watch"], words: [], below: null })}
          options={[["new", "Something new appears on it"], ["drop", "The price drops"], ["price", "The price goes up or down"]]} />
      )}</Field>
      {t.watch === "new" && <ListField label="Only if the new part mentions" hint="Optional. One of several is enough. Separate them with commas." placeholder="in stock, designer" value={t.words} onChange={(words) => onChange({ ...t, words })} />}
      {t.watch === "drop" && <Field label="To this price or less" hint="Optional. In the currency the page shows. Leave empty for any lower price.">{(p) => <Input {...p} type="number" min="0.01" step="any" inputMode="decimal" value={t.below ?? ""} placeholder="65000" onChange={(e) => onChange({ ...t, below: Number(e.target.value) > 0 ? Number(e.target.value) : null })} />}</Field>}
      <p className="text-muted-foreground">Jarvis looks every 15 minutes. {t.watch === "new" ? "Changed numbers and dates alone don’t count, unless they are beside your words." : "Once it’s on, the routine shows the price Jarvis found. Check that it’s the right one."} Each start counts as one of your tasks for the day.</p>
    </>
  );
}

function GitHubFields({ value: t, onChange, error }: { value: GitHubTrigger; onChange: (t: GitHubTrigger) => void; error?: string }) {
  return (
    <>
      <Field label="Start when">{(p) => (
        <Pick {...p} className="w-full" value={t.watch} onChange={(v) => onChange({ ...t, watch: v as GitHubTrigger["watch"], branch: "", words: v === "failed" ? [] : t.words })}
          options={[["pull", "A pull request is opened"], ["review_asked", "Someone asks for your review"], ["review", "Someone reviews a pull request"], ["issue", "A new issue is made"], ["assigned", "An issue is assigned to you"], ["comment", "Someone comments"], ["failed", "Checks fail, such as tests"]]} />
      )}</Field>
      <Field label="Only in this repository" error={error} hint="Optional. Leave empty for all the ones you chose in Apps.">{(p) => <Input {...p} autoCapitalize="none" autoCorrect="off" maxLength={300} value={t.repo} placeholder="acme/web" onChange={(e) => onChange({ ...t, repo: e.target.value })} />}</Field>
      {t.watch === "failed" ? <Field label="Only on this branch" hint="Optional.">{(p) => <Input {...p} autoCapitalize="none" autoCorrect="off" maxLength={200} value={t.branch} placeholder="main" onChange={(e) => onChange({ ...t, branch: e.target.value })} />}</Field>
        : <ListField label="Only if the title mentions" hint="Optional. One of several is enough. Separate them with commas." placeholder="bug, crash" value={t.words} onChange={(words) => onChange({ ...t, words })} />}
      <p className="text-muted-foreground">Needs GitHub connected in Apps, with the repository chosen there. It starts within about a minute. {t.watch === "review" || t.watch === "comment" ? "Comments by other bots don’t count. " : ""}{t.watch === "pull" ? "A draft counts once it’s ready for review. " : ""}{t.watch === "assigned" || t.watch === "review_asked" || t.watch === "failed" ? "" : "In a public repository, anyone can start it. "}{OWN}</p>
    </>
  );
}

function LinearFields({ value: t, onChange, error }: { value: LinearTrigger; onChange: (t: LinearTrigger) => void; error?: string }) {
  return (
    <>
      <Field label="Start when">{(p) => (
        <Pick {...p} className="w-full" value={t.watch} onChange={(v) => onChange({ ...t, watch: v as LinearTrigger["watch"], status: "" })}
          options={[["new", "A new issue is made"], ["assigned", "An issue is assigned to you"], ["status", "An issue moves to a status"]]} />
      )}</Field>
      {t.watch === "status" && <Field label="Which status" error={error}>{(p) => <Input {...p} maxLength={80} value={t.status} placeholder="Done" onChange={(e) => onChange({ ...t, status: e.target.value })} />}</Field>}
      <Field label="Only in this team" hint="Optional. Its name or its short key.">{(p) => <Input {...p} maxLength={80} value={t.team} placeholder="Web" onChange={(e) => onChange({ ...t, team: e.target.value })} />}</Field>
      <ListField label="Only if the title mentions" hint="Optional. One of several is enough. Separate them with commas." placeholder="bug, crash" value={t.words} onChange={(words) => onChange({ ...t, words })} />
      <p className="text-muted-foreground">Needs Linear connected in Apps. Jarvis looks every 2 minutes. {OWN}</p>
    </>
  );
}

function NotionFields({ value: t, onChange, error }: { value: NotionTrigger; onChange: (t: NotionTrigger) => void; error?: string }) {
  return (
    <>
      <Field label="Start when">{(p) => (
        <Pick {...p} className="w-full" value={t.watch} onChange={(v) => onChange({ ...t, watch: v as NotionTrigger["watch"] })}
          options={[["new", "Something new is in a database"], ["change", "A page changes"], ["comment", "Someone comments on a page"]]} />
      )}</Field>
      <Field label={t.watch === "new" ? "Link of the database" : "Link of the page"} error={error} hint={t.watch === "new" ? "In Notion, open it and copy its link. The link of a view with a filter, such as Status is Done, starts it when something enters that view." : t.watch === "change" ? "In Notion, press Share, then Copy link. Comments don’t count as a change." : "In Notion, press Share, then Copy link."}>{(p) => <Input {...p} inputMode="url" autoCapitalize="none" autoCorrect="off" maxLength={500} value={t.url} placeholder="https://www.notion.so/…" onChange={(e) => onChange({ ...t, url: e.target.value })} />}</Field>
      <p className="text-muted-foreground">Needs Notion connected in Apps. {t.watch === "comment" ? "Jarvis looks every 2 minutes. Replies count too, and so do your own comments." : "Jarvis looks every 2 minutes, and waits until nobody has typed for a moment."} {OWN}</p>
    </>
  );
}

const OWN = "What Jarvis changes there itself never starts it. It works on up to 10 an hour, and each counts as one of your tasks for the day.";

function EmailFields({ value: t, onChange, error }: { value: EmailTrigger; onChange: (t: EmailTrigger) => void; error?: string }) {
  return (
    <>
      <ListField label="From" hint="Addresses or whole domains. Separate several with commas." placeholder="asha@example.com, example.com" value={t.from} onChange={(from) => onChange({ ...t, from })} />
      <ListField label="Subject has" hint="One of several is enough. Separate them with commas." placeholder="invoice, payment due" value={t.subject} onChange={(subject) => onChange({ ...t, subject })} />
      <ListField label="Email mentions" placeholder="refund" value={t.words} onChange={(words) => onChange({ ...t, words })} />
      {error && <p role="alert" className="text-destructive">{error}</p>}
      <p className="text-muted-foreground">An email must fit every box you fill in. The bot is shown each one, and works on up to 10 an hour. Each counts as one of your tasks for the day.</p>
    </>
  );
}

/** Keeps what you type as it is, commas included, and hands on the list. */
function ListField({ label, hint, placeholder, value, onChange }: { label: string; hint?: string; placeholder: string; value: string[]; onChange: (list: string[]) => void }) {
  const [text, setText] = useState(value.join(", "));
  return <Field label={label} hint={hint}>{(p) => <Input {...p} autoCapitalize="none" value={text} placeholder={placeholder} onChange={(e) => { setText(e.target.value); onChange(e.target.value.split(",").map((x) => x.trim()).filter(Boolean)); }} />}</Field>;
}

/** Days, time and days off. holidays = whose to offer looking up, when the user asked to skip them. */
export function ScheduleFields({ value: s, onChange, error, holidays = "" }: { value: Schedule; onChange: (s: Schedule) => void; error?: string; holidays?: string }) {
  const [off, setOff] = useState("");
  const zone = useStore((st) => st.settings.timezone);
  return (
    <>
      <div><DayPicker days={s.days} onChange={(days) => onChange({ ...s, days })} />{error && <p role="alert" className="mt-1 text-destructive">{error}</p>}</div>
      <Field label="Time" hint={otherClock(zone) ? `In ${zone.replace(/_/g, " ")} time, from Settings.` : undefined}>{(p) => <Input {...p} type="time" className="w-36" value={s.time} onChange={(e) => e.target.value && onChange({ ...s, time: e.target.value })} />}</Field>
      <div>
        <Field label="Days off" hint={holidays && !s.skip.length ? "You asked it to skip holidays. Find the dates below, or it runs on them too." : "It won’t run on these dates."}>{(p) => (
          <div className="flex gap-2">
            <Input {...p} type="date" className="w-44" min={new Date().toLocaleDateString("en-CA")} value={off} onChange={(e) => setOff(e.target.value)} />
            <Button type="button" variant="outline" disabled={!off || s.skip.some((d) => d.startsWith(off))} onClick={() => { onChange({ ...s, skip: addDays(s.skip, [off]) }); setOff(""); }}>Add</Button>
          </div>
        )}</Field>
        {s.skip.length > 0 && <ul className="mt-2.5 flex flex-wrap gap-2">{s.skip.map((d) => <li key={d} className="flex h-8 items-center gap-1 rounded-md bg-secondary pr-1 pl-2.5">{dayOff(d)}<button type="button" aria-label={`Remove ${dayOff(d)}`} onClick={() => onChange({ ...s, skip: s.skip.filter((x) => x !== d) })} className="grid size-6 place-items-center rounded-sm hover:bg-background"><X className="size-3.5" /></button></li>)}</ul>}
        <Holidays start={holidays} onAdd={(days) => onChange({ ...s, skip: addDays(s.skip, days) })} />
      </div>
    </>
  );
}

/** Days off are kept as "2027-01-26 Republic Day"; the name is optional. */
const dayOff = (d: string) => `${shortDate(`${d.slice(0, 10)}T12:00`)}${d.slice(10)}`;
const addDays = (old: string[], more: string[]) => [...new Map([...old, ...more].map((d) => [d.slice(0, 10), d])).values()].sort();

/** Looks up a list of holidays online. Nothing is added until you've seen the list and where it came from. */
function Holidays({ start, onAdd }: { start: string; onAdd: (days: string[]) => void }) {
  const [about, setAbout] = useState(start);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [found, setFound] = useState<{ days: string[]; url: string } | null>(null);
  async function look() {
    if (about.trim().length < 2) return setError("Say whose holidays, such as the NSE stock market.");
    setBusy(true);
    setError("");
    setFound(null);
    try {
      const list = await findDaysOff(about.trim());
      if (list.days.length) setFound(list);
      else setError("No list looked reliable. Try other words, or add the days yourself.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Those days couldn’t be looked up.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="mt-4">
      <Field label="Or find public holidays" error={error}>{(p) => (
        <div className="flex gap-2">
          <Input {...p} maxLength={100} value={about} placeholder="NSE stock market" onChange={(e) => setAbout(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void look(); } }} />
          <Button type="button" variant="outline" disabled={busy} onClick={() => void look()}>{busy && <Loader className="animate-spin" />}Find</Button>
        </div>
      )}</Field>
      {found && (
        <div role="status" className="mt-3 rounded-lg bg-muted p-4">
          <p className="font-medium">Is this list right?</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">{found.days.map((d) => <li key={d}>{dayOff(d)}</li>)}</ul>
          <p className="mt-2 text-muted-foreground [overflow-wrap:anywhere]">From <a href={found.url} target="_blank" rel="noopener noreferrer" className="font-medium text-link hover:underline">{found.url}</a></p>
          <div className="mt-3 flex gap-2"><Button type="button" size="sm" onClick={() => { onAdd(found.days); setFound(null); }}>Add {found.days.length} days</Button><Button type="button" size="sm" variant="ghost" onClick={() => setFound(null)}>Don’t add</Button></div>
        </div>
      )}
    </div>
  );
}
