import { Ellipsis, Loader, Pencil, ShieldAlert, ShieldCheck, Undo2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Field } from "@/components/app/field";
import { FileChips } from "@/components/app/file-chips";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { answerTask } from "@/data/store";
import type { PendingAction, Task } from "@/data/types";
import { askTitle, canAlwaysAllow, HAND_OVER, REPLY, type AskWords, type Edits, type FileRef } from "@/lib/api";
import { argRows, clock, dayName, text } from "@/lib/format";
import { cn } from "@/lib/utils";

const KNOWN: Record<string, AskWords> = {
  send_email: { title: "Send this email?", yes: "Send email", no: "Don’t send", done: "Email approved", declined: "The email wasn’t sent" },
  create_calendar_event: { title: "Add this to your calendar?", yes: "Add to calendar", no: "Don’t add", done: "Event approved", declined: "Nothing was added to your calendar" },
  add_sheet_rows: { title: "Add these rows to the sheet?", yes: "Add rows", no: "Don’t add", done: "Approved. Adding", declined: "Nothing was added" },
  change_sheet_cells: { title: "Change these cells?", yes: "Change them", no: "Don’t change", done: "Approved. Changing", declined: "Nothing was changed" },
  edit_google_file: { title: "Edit this file?", yes: "Edit it", no: "Don’t edit", done: "Approved. Editing", declined: "Nothing was changed" },
  add_slide: { title: "Add this slide?", yes: "Add slide", no: "Don’t add", done: "Approved. Adding", declined: "No slide was added" },
  create_google_file: { title: "Make this file in your Drive?", yes: "Make it", no: "Don’t make", done: "Approved. Making", declined: "No file was made" },
  [HAND_OVER]: { title: "Your turn on this website", yes: "Open the browser", no: "Stop this task", done: "", declined: "The task is stopped" },
  [REPLY]: { title: "The reply is here", yes: "Mark as done", no: "", done: "Marked as done", declined: "" },
  create_bot: { title: "Create this bot?", yes: "Create bot", no: "Don’t create", done: "Bot created", declined: "No bot was created" },
  change_bot: { title: "Save these changes?", yes: "Save changes", no: "Don’t save", done: "Changes saved", declined: "Nothing was changed" },
  browser_sign_in: { title: "Sign in with your saved login?", yes: "Sign in", no: "Don’t sign in", done: "Approved. Signing in", declined: "It didn’t sign in" },
  api_send: { title: "Send this to the service?", yes: "Send it", no: "Don’t send", done: "Approved. Sending", declined: "Nothing was sent" },
  own_change: { title: "Do this in your app?", yes: "Do it", no: "Don’t", done: "Approved. Doing it", declined: "Nothing was changed" },
  browser_submit: { title: "Press this button on the website?", yes: "Press it", no: "Don’t press it", done: "Approved. Carrying on", declined: "Nothing was pressed" },
};
/** The words for a request. The button always says what will happen. A connected app brings its own. */
export const askWords = (a: Pick<PendingAction, "tool_name" | "words">): AskWords => a.words ?? KNOWN[a.tool_name] ?? { title: askTitle(a), yes: "Yes, go ahead", no: "No", done: "Approved. Carrying on", declined: "Nothing was done" };

const Details = ({ rows, className }: { rows: [string, string][]; className?: string }) => rows.length > 0 && (
  <dl className={cn("grid grid-cols-[minmax(4.5rem,auto)_1fr] gap-x-4 gap-y-1.5", className)}>
    {rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="whitespace-pre-wrap [overflow-wrap:anywhere]">{v}</dd></div>)}
  </dl>
);

/** The files that go out with it, each open to check before saying yes. */
function AskFiles({ args }: { args: Record<string, unknown> }) {
  const files = Array.isArray(args.files) ? (args.files as FileRef[]) : [];
  if (!files.length) return null;
  return <div className="mt-4 border-t pt-4"><p className="mb-2 font-medium">{files.length === 1 ? "1 file goes with it" : `${files.length} files go with it`}</p><FileChips files={files} label="Files in this email" /></div>;
}

/** What will happen, shown as the thing itself: the email, the slot in the day, the website. Every detail is shown, known or not. */
export function AskPreview({ action: { tool_name: tool, arguments: a } }: { action: PendingAction }) {
  if (tool === "send_email" || tool === REPLY) {
    const body = tool === REPLY ? "message" : "body";
    return (
      <div>
        <Details className="border-b pb-4" rows={argRows(a, [body, "files"])} />
        <p className="max-w-[62ch] pt-4 text-base whitespace-pre-wrap [overflow-wrap:anywhere]">{text(a[body])}</p>
        <AskFiles args={a} />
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
  if (tool === "own_change") // where it goes and everything that is sent
    return <div><Details className="text-base" rows={argRows(a, ["arguments", "version"])} /><div className="mt-4"><p className="mb-1.5 font-medium">What is sent</p><pre className="max-h-80 overflow-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">{JSON.stringify(a.arguments, null, 2)}</pre></div></div>;
  if (tool === "api_send") // everything that goes out, exactly as it is
    return <div><Details className="text-base" rows={argRows(a, ["body", "params"])} />{(["params", "body"] as const).filter((k) => a[k] != null).map((k) => <div key={k} className="mt-4"><p className="mb-1.5 font-medium">{k === "body" ? "What is sent" : "Added to the address"}</p><pre className="max-h-80 overflow-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">{JSON.stringify(a[k], null, 2)}</pre></div>)}</div>;
  const rows = argRows(a);
  if (tool === "create_bot" || tool === "change_bot")
    return (
      <dl className="space-y-4">
        {rows.map(([k, v]) => <div key={k}><dt className="font-medium">{k}</dt><dd className="mt-0.5 max-w-[62ch] whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{v}</dd></div>)}
      </dl>
    );
  if (tool === "browser_sign_in") return <div><Details className="text-base" rows={rows} /><p className="mt-4 flex items-center gap-2 text-muted-foreground"><ShieldCheck className="size-4 shrink-0" aria-hidden="true" />The bot never sees the password.</p></div>;
  return rows.length ? <Details className="text-base" rows={rows} /> : <p className="text-base text-muted-foreground">There are no other details.</p>;
}

const label = (key: string) => key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, " ");
/** The same, with its texts open to change. Who gets it stays as it was shown. */
function AskEditor({ action, edits, onEdit }: { action: PendingAction; edits: Edits; onEdit: (e: Edits) => void }) {
  return (
    <div className="grid gap-4">
      <Details rows={argRows(action.arguments, [...Object.keys(edits), "files"])} />
      {Object.entries(edits).map(([k, v]) => (
        <Field key={k} label={label(k)} error={v.trim() ? "" : "This can’t be empty."}>
          {(p) => k === "subject" || k === "title"
            ? <Input {...p} value={v} onChange={(e) => onEdit({ ...edits, [k]: e.target.value })} />
            : <Textarea {...p} maxLength={20000} className="min-h-44 text-base md:text-base" value={v} onChange={(e) => onEdit({ ...edits, [k]: e.target.value })} />}
        </Field>
      ))}
      <AskFiles args={action.arguments} />
    </div>
  );
}

type AskActions = { action: PendingAction; onYes: (always: boolean, edits: Edits) => void; onNo: () => void; busy?: boolean; botName?: string; className?: string };
/** The request with its buttons. Used on Home, on a task and in a chat. */
export function AskCard({ action, onYes, onNo, busy, botName = "Jarvis", className }: AskActions) {
  const words = askWords(action);
  const [edits, setEdits] = useState<Edits | null>(null);
  const texts = action.editable ?? [];
  const stuck = busy || (!!edits && Object.values(edits).some((v) => !v.trim()));
  return (
    <div className={cn("overflow-hidden rounded-lg border bg-card shadow-sm", className)}>
      {action.reason && <p className="flex gap-2.5 border-b px-5 py-3.5 sm:px-6"><ShieldAlert className="mt-0.5 size-4 shrink-0 text-attention" aria-hidden="true" /><span className="min-w-0 [overflow-wrap:anywhere]"><span className="font-medium">This may not be what you asked for.</span> <span className="text-muted-foreground">{action.reason}</span></span></p>}
      <div className="p-5 sm:p-6">{edits ? <AskEditor action={action} edits={edits} onEdit={setEdits} /> : <AskPreview action={action} />}</div>
      <div className="flex flex-wrap items-center gap-2 border-t bg-muted px-5 py-3 sm:px-6">
        <Button disabled={stuck} onClick={() => onYes(false, edits ?? {})}>{busy && <Loader className="animate-spin" />}{words.yes}</Button>
        {texts.length > 0 && <Button variant="outline" disabled={busy} onClick={() => setEdits(edits ? null : Object.fromEntries(texts.map((k) => [k, text(action.arguments[k])])))}>{edits ? <><Undo2 />Undo changes</> : <><Pencil />Edit</>}</Button>}
        {words.no && <Button variant="ghost" disabled={busy} onClick={onNo}>{words.no}</Button>}
        {canAlwaysAllow(action) && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="ml-auto" disabled={stuck} aria-label="More choices"><Ellipsis /></Button></DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-w-72">
              <DropdownMenuItem onSelect={() => onYes(true, edits ?? {})}>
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
  const words = askWords(action);
  const answer = async (yes: boolean, always = false, edits: Edits = {}) => {
    setBusy(true);
    const ok = await answerTask(task, yes, always, edits);
    setBusy(false);
    if (ok) toast.success(yes ? words.done : words.declined, always ? { description: `${botName} won’t ask about this again.` } : undefined);
  };
  return <AskCard key={action.action_id} action={action} busy={busy} botName={botName} className={className} onYes={(always, edits) => (action.tool_name === HAND_OVER ? navigate("/browser") : void answer(true, always, edits))} onNo={() => void answer(false)} />;
}
