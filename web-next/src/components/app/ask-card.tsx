import { Ellipsis, Loader, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { answerTask } from "@/data/store";
import type { PendingAction, Task } from "@/data/types";
import { canAlwaysAllow, HAND_OVER, REPLY, toolLabel } from "@/lib/api";
import { argRows, clock, dayName, text } from "@/lib/format";
import { cn } from "@/lib/utils";

type Words = { title: string; yes: string; no: string; done: string; not: string };
const KNOWN: Record<string, Words> = {
  send_email: { title: "Send this email?", yes: "Send email", no: "Don’t send", done: "Email approved", not: "The email wasn’t sent" },
  create_calendar_event: { title: "Add this to your calendar?", yes: "Add to calendar", no: "Don’t add", done: "Event approved", not: "Nothing was added to your calendar" },
  [HAND_OVER]: { title: "Your turn on this website", yes: "Open the browser", no: "Stop this task", done: "", not: "The task is stopped" },
  [REPLY]: { title: "The reply is here", yes: "Mark as done", no: "", done: "Marked as done", not: "" },
  create_bot: { title: "Create this bot?", yes: "Create bot", no: "Don’t create", done: "Bot created", not: "No bot was created" },
  change_bot: { title: "Save these changes?", yes: "Save changes", no: "Don’t save", done: "Changes saved", not: "Nothing was changed" },
  github_comment: { title: "Post this comment on GitHub?", yes: "Post comment", no: "Don’t post", done: "Comment approved", not: "The comment wasn’t posted" },
  github_review: { title: "Post this review on GitHub?", yes: "Post review", no: "Don’t post", done: "Review approved", not: "The review wasn’t posted" },
  github_create_issue: { title: "Create this GitHub issue?", yes: "Create issue", no: "Don’t create", done: "Issue approved", not: "No issue was created" },
  github_change_issue: { title: "Change this GitHub issue?", yes: "Change issue", no: "Don’t change", done: "Change approved", not: "The issue wasn’t changed" },
  browser_submit: { title: "Press this button on the website?", yes: "Press it", no: "Don’t press it", done: "Approved. Carrying on", not: "Nothing was pressed" },
};
/** The words for a request. The button always says what will happen. */
export const askWords = (tool: string): Words => KNOWN[tool] ?? { title: `${toolLabel(tool)}?`, yes: "Yes, go ahead", no: "No", done: "Approved. Carrying on", not: "Nothing was done" };

const Details = ({ rows, className }: { rows: [string, string][]; className?: string }) => rows.length > 0 && (
  <dl className={cn("grid grid-cols-[minmax(4.5rem,auto)_1fr] gap-x-4 gap-y-1.5", className)}>
    {rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="whitespace-pre-wrap [overflow-wrap:anywhere]">{v}</dd></div>)}
  </dl>
);

/** What will happen, shown as the thing itself: the email, the slot in the day, the website. Every detail is shown, known or not. */
export function AskPreview({ action: { tool_name: tool, arguments: a } }: { action: PendingAction }) {
  if (tool === "send_email" || tool === REPLY) {
    const body = tool === REPLY ? "message" : "body";
    return (
      <div>
        <Details className="border-b pb-4" rows={argRows(a, [body])} />
        <p className="max-w-[62ch] pt-4 text-base whitespace-pre-wrap [overflow-wrap:anywhere]">{text(a[body])}</p>
      </div>
    );
  }
  const start = new Date(text(a.start));
  const end = new Date(text(a.end));
  if (tool === "create_calendar_event" && !Number.isNaN(start.getTime()) && !Number.isNaN(end.getTime())) {
    const mins = (end.getTime() - start.getTime()) / 60_000;
    const guests = text(a.attendees);
    const hours = [start.getHours() - 1, start.getHours(), start.getHours() + 1, start.getHours() + 2];
    return (
      <div className="grid gap-5 sm:grid-cols-[1fr_1.1fr]">
        <div>
          <p className="text-lg font-semibold tracking-[-0.012em] [overflow-wrap:anywhere]">{text(a.title)}</p>
          <p className="mt-1 text-base">{dayName(start)}, {clock(start)} to {dayName(start) !== dayName(end) && `${dayName(end)}, `}{clock(end)}</p>
          {guests && <p className="mt-3 text-muted-foreground"><span className="[overflow-wrap:anywhere]">{guests}</span> will get an invitation straight away.</p>}
          <Details className="mt-3" rows={argRows(a, ["title", "start", "end", "attendees"])} />
        </div>
        {mins <= 180 && start.getMinutes() + mins <= 180 && (
          <div className="relative h-44 overflow-hidden rounded-md border bg-muted" aria-hidden="true">
            {hours.map((h, i) => <div key={h} className="absolute inset-x-0 border-t text-xs text-muted-foreground first:border-t-0" style={{ top: i * 44 }}><span className="absolute top-1 left-2">{clock(new Date(2000, 0, 1, h))}</span></div>)}
            <div className="absolute right-2 left-20 overflow-hidden rounded-sm bg-primary px-2.5 text-xs leading-[22px] font-medium text-primary-foreground" style={{ top: 44 + (start.getMinutes() / 60) * 44 + 1, height: Math.max(22, (mins / 60) * 44 - 2) }}>{text(a.title)}</div>
          </div>
        )}
      </div>
    );
  }
  if (tool === HAND_OVER)
    return (
      <div>
        {text(a.website) && <p className="text-lg font-semibold tracking-[-0.012em] [overflow-wrap:anywhere]">{text(a.website)}</p>}
        <p className="mt-1 max-w-[56ch] text-base">{text(a.bot_says) || "Do your part on the page, then hand it back."}</p>
        <Details className="mt-3" rows={argRows(a, ["website", "bot_says"])} />
        <p className="mt-4 flex items-center gap-2 text-muted-foreground"><ShieldCheck className="size-4 shrink-0" aria-hidden="true" />What you type goes straight to the website, not to the bot.</p>
      </div>
    );
  const rows = argRows(a);
  if (tool === "create_bot" || tool === "change_bot")
    return (
      <dl className="space-y-4">
        {rows.map(([k, v]) => <div key={k}><dt className="font-medium">{k}</dt><dd className="mt-0.5 max-w-[62ch] whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{v}</dd></div>)}
      </dl>
    );
  return rows.length ? <Details className="text-base" rows={rows} /> : <p className="text-base text-muted-foreground">There are no other details.</p>;
}

type AskActions = { action: PendingAction; onYes: (always?: boolean) => void; onNo: () => void; busy?: boolean; botName?: string; className?: string };
/** The request with its buttons. Used on Home, on a task and in a chat. */
export function AskCard({ action, onYes, onNo, busy, botName = "Jarvis", className }: AskActions) {
  const words = askWords(action.tool_name);
  return (
    <div className={cn("overflow-hidden rounded-lg border bg-card shadow-sm", className)}>
      <div className="p-5 sm:p-6"><AskPreview action={action} /></div>
      <div className="flex flex-wrap items-center gap-2 border-t bg-muted px-5 py-3 sm:px-6">
        <Button disabled={busy} onClick={() => onYes()}>{busy && <Loader className="animate-spin" />}{words.yes}</Button>
        {words.no && <Button variant="ghost" disabled={busy} onClick={onNo}>{words.no}</Button>}
        {canAlwaysAllow(action.tool_name) && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="ml-auto" disabled={busy} aria-label="More choices"><Ellipsis /></Button></DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-w-72">
              <DropdownMenuItem onSelect={() => onYes(true)}>
                <span><span className="block font-medium">{words.yes}, and stop asking</span><span className="text-xs text-muted-foreground">{botName} will do this by itself from now on. You can change it on the bot’s page.</span></span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </div>
  );
}

/** A task's request, wired to the server. */
export function TaskAsk({ task, botName = "Jarvis", className }: { task: Task; botName?: string; className?: string }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const action = task.pending_action;
  if (!action) return null;
  const words = askWords(action.tool_name);
  const answer = async (yes: boolean, always = false) => {
    setBusy(true);
    const ok = await answerTask(task, yes, always);
    setBusy(false);
    if (ok) toast.success(yes ? words.done : words.not, always ? { description: `${botName} won’t ask about this again.` } : undefined);
  };
  return <AskCard key={action.action_id} action={action} busy={busy} botName={botName} className={className} onYes={(always) => (action.tool_name === HAND_OVER ? navigate("/browser") : void answer(true, always))} onNo={() => void answer(false)} />;
}
