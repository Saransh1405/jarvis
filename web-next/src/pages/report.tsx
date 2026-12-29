import { ChartLine, Check, Copy, Ellipsis, Link2, Loader, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { Field, Pick, SwitchRow } from "@/components/app/field";
import { EmptyState, ListSkeleton, LoadError, Page, Section } from "@/components/app/page";
import { ReportBlocks } from "@/components/app/report-blocks";
import { BotAvatar } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { addReportComment, botOf, deleteReport, deleteReportComment, isWorking, loadReport, pressReportButton, refreshReport, shareReport, useFollowTask, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import type { Report } from "@/lib/api";
import { agoInline, startText } from "@/lib/format";

const NEED: Resource[] = ["bots", "tasks", "routines"];
const BACK = { to: "/reports", label: "Reports" };

export default function ReportPage() {
  const { id = "" } = useParams();
  return <OneReport key={id} id={id} />;
}

function OneReport({ id }: { id: string }) {
  const [report, setReport] = useState<Report | null>(null);
  const [problem, setProblem] = useState("");
  const tasks = useStore((s) => s.tasks);
  const bots = useStore((s) => s.bots);
  const routines = useStore((s) => s.routines);
  const navigate = useNavigate();
  const confirm = useConfirm();
  const [job, setJob] = useState(""); // the refresh started here
  const [pressing, setPressing] = useState("");
  const [sharing, setSharing] = useState(false);
  const [about, setAbout] = useState("");
  const [asked, setAsked] = useState(0); // goes up when the comment box should take the cursor

  const load = useCallback(async () => {
    const got = await loadReport(id);
    if (typeof got === "string") setProblem(got);
    else { setReport(got); setProblem(""); }
  }, [id]);
  // Look again whenever a task that may have changed it moves on, and when the user comes back to this tab.
  const updating = tasks.find((t) => t.id === job) ?? tasks.find((t) => report?.skill_id && t.routine_id === report.skill_id && (isWorking(t) || t.status === "waiting"));
  const moves = tasks.filter((t) => t.id === job || (report?.skill_id && t.routine_id === report.skill_id) || t.reports?.some((r) => r.id === id)).map((t) => t.id + t.status).join();
  useEffect(() => void load(), [load, moves]);
  useEffect(() => {
    const back = () => { if (!document.hidden) void load(); };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [load]);
  const busy = Boolean(updating && isWorking(updating));
  useFollowTask(updating?.id ?? "", busy);

  if (problem === "gone") return <Page title="Report not found" back={BACK}><EmptyState icon={ChartLine} title="This report isn’t here any more" action={<Button asChild><Link to="/reports">See all reports</Link></Button>}>It was deleted, or it belongs to another account.</EmptyState></Page>;
  if (!report) return <Page title="Report" back={BACK} header={<></>}>{problem ? <LoadError what="This report" why={problem} retry={() => { setProblem(""); void load(); }} /> : <ListSkeleton />}</Page>;

  const r = report;
  const bot = botOf(bots, r.bot_id);
  const routine = routines.find((x) => x.id === r.skill_id);
  const repeats = routine && startText(routine);
  const open = r.comments.filter((c) => !c.done).length;
  const refresh = async () => { const t = await refreshReport(r.id); if (t) setJob(t.id); };
  const press = async (b: { skill_id: string; skill: string }) => {
    setPressing(b.skill_id);
    const t = await pressReportButton(r.id, b.skill_id);
    setPressing("");
    if (t) toast.success(`“${b.skill}” started`, { action: { label: "Watch", onClick: () => navigate(`/tasks/${t.id}`) } });
  };
  const automate = () => navigate("/routines?new=1", { state: { start: {
    name: `Update ${r.name}`.slice(0, 80), bot_id: r.bot_id, steps: [], schedule: { days: [0, 1, 2, 3, 4], time: "09:00", skip: [] }, trigger: null,
    instructions: `Bring my live report “${r.name}” up to date. Open it with open_report first. Look up what has changed, keep what is still right, and save it under the same name. Then tell me in two lines what changed.`,
  } } });
  const remove = () => confirm.ask({ title: `Delete “${r.name}”?`, body: `The report and your comments on it go for good${r.shared ? ", and its link stops working" : ""}. ${repeats ? "The routine that updates it stays, and would make it again. Turn that off in Routines." : ""}`, yes: "Delete report", onYes: () => void deleteReport(r.id).then((ok) => { if (ok) { toast.success("Report deleted"); navigate("/reports"); } }) });

  return (
    <Page
      title={r.name} need={NEED} back={BACK} width="narrow"
      header={
        <header className="mb-8 flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
          <div className="min-w-0 flex-1 basis-72">
            <h1 className="text-2xl font-semibold tracking-[-0.022em] [overflow-wrap:anywhere]">{r.name}</h1>
            <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2 text-muted-foreground"><Link to={`/bots/${bot.id}`} className="flex items-center gap-2 hover:text-foreground"><BotAvatar bot={bot} size="sm" />{bot.name}</Link><span>Updated {agoInline(r.updated_at)}</span>{r.shared && <span className="flex items-center gap-1.5"><Link2 className="size-4" aria-hidden="true" />Shared</span>}</div>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" disabled={busy} onClick={() => void refresh()}><RefreshCw className={busy ? "animate-spin" : undefined} />{busy ? "Updating" : "Update now"}</Button>
            <Button variant="outline" onClick={() => setSharing(true)}><Link2 />Share</Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild><Button variant="outline" size="icon" aria-label="More for this report"><Ellipsis /></Button></DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {!repeats && <DropdownMenuItem onSelect={automate}>Update it by itself</DropdownMenuItem>}
                {routine?.last_task_id && <DropdownMenuItem onSelect={() => navigate(`/tasks/${routine.last_task_id}`)}>Open the last update</DropdownMenuItem>}
                <DropdownMenuItem variant="destructive" onSelect={remove}><Trash2 />Delete</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>
      }
    >
      <div role="status">
        {updating && (busy || updating.status === "waiting" || updating.status === "failed") && (
          <p className="mb-6 rounded-lg bg-muted px-4 py-3">{busy ? `${bot.name} is working on this report. It changes here when it’s done.` : updating.status === "waiting" ? `${bot.name} needs your OK before it can carry on.` : `The last update didn’t finish${updating.error ? `: ${updating.error}` : "."}`} <Link to={`/tasks/${updating.id}`} className="font-medium text-link hover:underline">Open the task</Link></p>
        )}
      </div>
      <ReportBlocks blocks={r.blocks} press={(b) => void press(b)} pressing={pressing} comment={(title) => { setAbout(title); setAsked((n) => n + 1); }} />

      <p className="mt-8 text-muted-foreground">{repeats ? <>Updated by the routine <Link to="/routines" className="font-medium text-link hover:underline">{routine.name}</Link>, {repeats.charAt(0).toLowerCase() + repeats.slice(1)}{routine.paused && ", which is off now"}.</> : <>It changes when you ask. <button onClick={automate} className="font-medium text-link hover:underline">Update it by itself</button></>}</p>

      <Section title="Comments" className="mt-10" note={`Tell ${bot.name} what to change. It follows your comments at the next update. Only you can see them.`}>
        <Comments report={r} about={about} setAbout={setAbout} asked={asked} changed={load} />
        {open > 0 && !busy && <p className="mt-4 flex flex-wrap items-center gap-3"><Button onClick={() => void refresh()}><RefreshCw />Update with {open === 1 ? "this comment" : `these ${open} comments`}</Button></p>}
      </Section>
      <ShareDialog report={r} open={sharing} setOpen={setSharing} changed={load} />
      {confirm.dialog}
    </Page>
  );
}

function Comments({ report: r, about, setAbout, asked, changed }: { report: Report; about: string; setAbout: (t: string) => void; asked: number; changed: () => Promise<void> }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const hint = useId();
  useEffect(() => { if (asked) { box.current?.scrollIntoView({ block: "center" }); box.current?.focus({ preventScroll: true }); } }, [asked]);
  const titles = r.blocks.flatMap((b) => ("title" in b ? [b.title] : []));
  const on = titles.includes(about) ? about : "";
  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    const ok = await addReportComment(r.id, text.trim(), on);
    if (ok) { setText(""); setAbout(""); await changed(); }
    setBusy(false);
  };
  return (
    <>
      {r.comments.length > 0 && (
        <ul className="mb-5 divide-y rounded-lg border bg-card">
          {r.comments.map((c) => (
            <li key={c.id} className="flex items-start gap-3 py-3 pr-3 pl-4">
              <div className="min-w-0 flex-1"><p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{c.text}</p><p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-xs text-muted-foreground">{c.done && <><Check className="size-3.5 text-success" aria-hidden="true" />Done,</>}{c.about && <span>{c.done ? "about" : "About"} “{c.about}”,</span>}{agoInline(c.created_at)}</p></div>
              <Button size="icon-sm" variant="ghost" className="text-muted-foreground" aria-label={`Delete the comment “${c.text.slice(0, 40)}”`} title="Delete" onClick={() => void deleteReportComment(r.id, c.id).then((ok) => { if (ok) void changed(); })}><Trash2 /></Button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(e) => void send(e)} className="space-y-3">
        <Textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} rows={3} aria-label="Your comment" aria-describedby={hint} placeholder="Such as: add Infosys to the chart" onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void send(e); }} />
        <div className="flex flex-wrap items-center justify-between gap-3">
          {titles.length > 0 ? <Pick aria-label="What the comment is about" className="max-w-full sm:max-w-80" value={on || "all"} onChange={(v) => setAbout(v === "all" ? "" : v)} options={[["all", "About the whole report"], ...titles.map((t) => [`${t}`, `About “${t}”`] as const)]} /> : <span />}
          <span id={hint} className="sr-only">Press Ctrl or Command with Enter to add it.</span>
          <Button type="submit" variant="outline" disabled={busy || !text.trim()}>{busy && <Loader className="animate-spin" />}Add comment</Button>
        </div>
      </form>
    </>
  );
}

function ShareDialog({ report: r, open, setOpen, changed }: { report: Report; open: boolean; setOpen: (o: boolean) => void; changed: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  // What follows # never leaves the browser, so the key isn't in any server's log.
  const link = r.share_key ? `${location.origin}/r#${r.share_key}` : "";
  const turn = async (on: boolean) => {
    setBusy(true);
    setCopied(false);
    if (await shareReport(r.id, on)) await changed();
    setBusy(false);
  };
  const copy = () => void navigator.clipboard.writeText(link).then(() => setCopied(true), () => toast.error("Couldn’t copy it", { description: "Select the link and copy it yourself." }));
  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); setCopied(false); }}>
      <DialogContent>
        <DialogHeader><DialogTitle>Share “{r.name}”</DialogTitle><DialogDescription>People with the link see this report without signing in, now and each time it changes. They don’t see your comments, its buttons or anything else of yours.</DialogDescription></DialogHeader>
        <div className="-mx-4"><SwitchRow label="Anyone with the link can see it" hint={r.shared ? "Switching this off stops the link for good. Switching it on again makes a new one." : "Off. Only you can see this report."} checked={r.shared} disabled={busy} onChange={(on) => void turn(on)} /></div>
        {link && <div className="space-y-3"><Field label="The link">{(p) => <Input {...p} readOnly value={link} onFocus={(e) => e.target.select()} />}</Field><div className="flex flex-wrap gap-2"><Button onClick={copy}>{copied ? <Check /> : <Copy />}{copied ? "Copied" : "Copy link"}</Button><Button asChild variant="outline"><a href={link} target="_blank" rel="noopener">See what they see</a></Button></div></div>}
      </DialogContent>
    </Dialog>
  );
}
