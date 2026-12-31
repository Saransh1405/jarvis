import { Loader, Pencil, Play, Power, RotateCcw, Square } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { findTask, improveRoutine, isWorking, pauseRoutine, retryTask, runRoutine, saveRoutine, stopTask, useFollowTask, useStore } from "@/data/store";
import type { Bot, Improved, Routine, Task } from "@/data/types";
import { agoInline, startText, when } from "@/lib/format";
import { askWords, TaskAsk } from "./ask-card";
import { Field } from "./field";
import { RichText } from "./rich-text";
import { RoutineAddress } from "./routine-address";

/** One of a bot's routines: try it, say what to change, try again, and turn it on. lead = this card has the screen's main button. */
export function RoutineTry({ routine: r, bot, lead, onEdit }: { routine: Routine; bot: Bot; lead: boolean; onEdit: () => void }) {
  const task = useStore((s) => s.tasks).reduce<Task | undefined>((last, t) => (t.routine_id === r.id && (!last || t.created_at > last.created_at) ? t : last), undefined);
  const working = task ? isWorking(task) : false;
  useFollowTask(task?.id ?? "", working);

  // The last run can be older than the tasks already loaded.
  const [looking, setLooking] = useState(false);
  const missing = !task && r.last_task_id;
  useEffect(() => {
    if (!missing) return;
    setLooking(true);
    void findTask(missing).finally(() => setLooking(false));
  }, [missing]);

  const [feedback, setFeedback] = useState("");
  const [offer, setOffer] = useState<Improved | null>(null);
  const [busy, setBusy] = useState("");
  const [seen, setSeen] = useState(r.instructions); // what the result shown was made with
  const during = async (what: string, work: () => Promise<unknown>) => { setBusy(what); await work(); setBusy(""); };

  async function start(instructions: string) {
    if (await runRoutine(r)) setSeen(instructions);
  }
  const ask = (e: FormEvent) => {
    e.preventDefault();
    void during("improve", async () => setOffer(await improveRoutine(r.id, feedback.trim())));
  };
  const accept = () => during("save", async () => {
    const instructions = offer!.instructions.trim();
    if (!(await saveRoutine({ name: r.name, instructions, steps: offer!.steps, schedule: r.schedule, trigger: r.trigger, bot_id: r.bot_id }, r.id))) return;
    setOffer(null);
    setFeedback("");
    await start(instructions);
  });
  const turn = (on: boolean) => during("turn", async () => { if (await pauseRoutine(r.id, !on)) toast.success(on ? `“${r.name}” is on` : `“${r.name}” is off`); });

  const byItself = r.schedule !== null || r.trigger !== null;
  const off = byItself && r.paused;
  const changed = seen !== r.instructions;
  const same = offer !== null && offer.instructions.trim() === r.instructions && offer.steps.join("\n") === r.steps.join("\n");
  const tried = task !== undefined && (task.status === "done" || Boolean(task.result));
  const ready = off && tried && !changed && !working;
  const running = task?.steps.find((s) => s.status === "running");
  const spin = (what: string) => busy === what && <Loader className="animate-spin" />;

  return (
    <article aria-label={r.name} className="min-w-0 rounded-xl border bg-card">
      <header className="flex flex-wrap items-start gap-x-4 gap-y-2 p-5">
        <div className="min-w-0 flex-1 basis-48">
          <h3 className="flex flex-wrap items-center gap-2 text-base font-semibold [overflow-wrap:anywhere]">{r.name}{byItself && <span className="rounded-sm bg-secondary px-2 py-0.5 text-xs font-medium">{r.paused ? "Off" : "On"}</span>}</h3>
          <p className="mt-0.5 text-muted-foreground">{startText(r) || "Started by you"}{r.trigger_now && `. Last price: ${r.trigger_now}`}{!bot.paused && !r.paused && r.next_run_at && `. Next: ${when(r.next_run_at)}`}</p>
        </div>
        <Button size="sm" variant="ghost" onClick={onEdit}><Pencil />Edit</Button>
      </header>
      <div className="space-y-5 border-t p-5">
        <details className="group"><summary className="w-fit cursor-pointer rounded-sm font-medium text-link hover:underline">What it does each time</summary><p className="mt-2 whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{r.instructions}</p></details>
        {r.last_error && !working && <p className="text-muted-foreground [overflow-wrap:anywhere]">{r.last_error}</p>}

        {r.trigger?.kind === "webhook" && <RoutineAddress routine={r} />}

        {!task && (looking ? <p className="text-muted-foreground" role="status">Loading the last result</p> : <p>{r.trigger?.kind === "webhook" ? "Send a test from your other app, then try it on what was sent. The result shows up here." : r.trigger?.kind === "github" ? "Try it on the newest one that fits. The result shows up here." : r.trigger?.kind === "linear" ? "Try it on the newest issue that fits. The result shows up here." : r.trigger?.kind === "notion" ? "Try it on what is in Notion now. The result shows up here." : r.trigger?.kind === "page" ? "Try it on the page as it is now. The result shows up here." : r.trigger ? "Try it on the newest email that fits. The result shows up here." : r.schedule ? "Try it once before you turn it on. The result shows up here." : "Try it. The result shows up here."}</p>)}
        {task && working && <div className="flex flex-wrap items-center gap-3"><AnimatedShinyText role="status" className="min-w-0 flex-1 basis-48 font-medium [overflow-wrap:anywhere]">{running?.name ?? "Getting started"}</AnimatedShinyText><Button size="sm" variant="outline" onClick={() => void stopTask(task.id).then((ok) => ok && toast.success("Stopped"))}><Square />Stop</Button></div>}
        {task?.pending_action && <div className="rounded-xl bg-attention-soft p-3"><h4 className="px-2 pt-1 pb-3 text-base font-semibold">{askWords(task.pending_action).title}</h4><TaskAsk task={task} botName={bot.name} /></div>}
        {task?.status === "watching" && <p>{task.watching ? "It’s waiting for an email reply." : "Another bot is doing part of it."} <Link to={`/tasks/${task.id}`} className="font-medium text-link hover:underline">See the task</Link></p>}
        {task?.status === "failed" && <div role="alert" className="rounded-lg bg-destructive-soft p-4"><p className="font-medium [overflow-wrap:anywhere]">{task.error ?? "Something went wrong"}</p><Button size="sm" variant="outline" className="mt-3" onClick={() => void retryTask(task.id)}><RotateCcw />Carry on from there</Button></div>}
        {task?.status === "cancelled" && !task.result && <p className="text-muted-foreground">You stopped the last try.</p>}
        {task && tried && !working && (
          <div>
            <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-4"><h4 className="font-medium">{changed ? "Result before your change" : "Last result"}</h4><Link to={`/tasks/${task.id}`} className="text-muted-foreground hover:underline">From {agoInline(task.updated_at)}, see how</Link></div>
            <div tabIndex={0} role="region" aria-label={`Result of ${r.name}`} className="max-h-105 overflow-y-auto rounded-lg bg-muted p-4 sm:p-5"><RichText text={task.result ?? "Done."} /></div>
          </div>
        )}

        {tried && !working && !offer && (
          <form onSubmit={ask} className="space-y-3">
            <Field label="Not quite right? Say what to change">{(p) => <Textarea {...p} rows={2} maxLength={1000} disabled={busy !== ""} value={feedback} onChange={(e) => setFeedback(e.target.value)} placeholder="Shorter, and only large companies" />}</Field>
            {feedback.trim().length > 1 && <Button type="submit" variant="outline" disabled={busy !== ""}>{spin("improve")}Change it</Button>}
          </form>
        )}
        {offer && (
          <div className="space-y-4">
            {offer.note && <p role="status" className="rounded-lg bg-muted p-4 [overflow-wrap:anywhere]">{offer.note}</p>}
            {!same && <Field label="New instructions" hint="Check them before it tries again.">{(p) => <Textarea {...p} rows={6} maxLength={4000} disabled={busy !== ""} value={offer.instructions} onChange={(e) => setOffer({ ...offer, instructions: e.target.value })} />}</Field>}
            <div className="flex flex-wrap gap-2">
              {!same && <Button disabled={busy !== "" || !offer.instructions.trim()} onClick={() => void accept()}>{spin("save")}Save and try again</Button>}
              <Button variant="outline" disabled={busy !== ""} onClick={() => setOffer(null)}>{same ? "OK" : "Keep it as it was"}</Button>
            </div>
          </div>
        )}

        {!offer && (
          <div className="flex flex-wrap gap-2">
            {ready && <Button variant={lead ? "default" : "outline"} disabled={busy !== ""} onClick={() => void turn(true)}>{spin("turn") || <Power />}Turn it on</Button>}
            {!working && !task?.pending_action && <Button variant={lead && !ready ? "default" : "outline"} disabled={busy !== "" || looking} onClick={() => void during("start", () => start(r.instructions))}>{spin("start") || (tried ? <RotateCcw /> : <Play />)}{tried ? "Try again" : "Try it now"}</Button>}
            {off && !ready && <Button variant="ghost" disabled={busy !== ""} onClick={() => void turn(true)}>{spin("turn")}Turn it on</Button>}
            {byItself && !r.paused && <Button variant="ghost" disabled={busy !== ""} onClick={() => void turn(false)}>{spin("turn")}Turn it off</Button>}
          </div>
        )}
      </div>
    </article>
  );
}
