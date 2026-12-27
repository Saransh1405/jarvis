import { CalendarDays, Check, GitPullRequest, Loader, Mail, Send, X, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { connectApp, linkTelegram, refresh, useStore } from "@/data/store";
import type { AppId, Connection } from "@/data/types";

export const APPS: Record<AppId, { name: string; icon: LucideIcon; about: string; can: string[]; wont: string[]; lose: string }> = {
  calendar: { name: "Google Calendar", icon: CalendarDays, about: "Find free times and add events", can: ["See your events and when you’re free", "Add events, after you say yes"], wont: ["Invite anyone without asking you"], lose: "Jarvis can’t see your events or find free times until you connect it again. Events it added stay." },
  gmail: { name: "Gmail", icon: Mail, about: "Find bills, sum up threads and write replies", can: ["Read and search your email when a task needs it", "Send an email, after you say yes"], wont: ["Send anything without asking you"], lose: "Tasks and routines that read your email will stop until you connect it again." },
  telegram: { name: "Telegram", icon: Send, about: "Get reminders and results on your phone", can: ["Send your reminders, morning brief and routine results", "Take new requests from you"], wont: ["See your other Telegram chats"], lose: "Reminders and results will only show up here." },
  github: { name: "GitHub", icon: GitPullRequest, about: "Review pull requests and keep up with issues", can: ["Read code, issues and pull requests in repositories you pick", "Post reviews, comments and issues, after you say yes"], wont: ["Approve or merge a pull request, or change your code"], lose: "Tasks and routines that use GitHub will stop until you connect it again. Reviews and comments it posted stay." },
};

/** What connecting an app allows, and the way to its own page. Google comes back to /apps/google and GitHub to /apps/github; Telegram is watched from here. */
function ConnectDialog({ id, open, onClose }: { id: AppId; open: boolean; onClose: () => void }) {
  const app = APPS[id];
  const telegram = id === "telegram";
  const owner = id === "github" ? "GitHub" : "Google"; // whose page it opens
  const linked = useStore((s) => s.connections).some((c) => c.id === id && c.connected);
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");
  const [waiting, setWaiting] = useState(false);

  useEffect(() => {
    if (!open || !telegram) return;
    let left = false;
    setLink("");
    setWaiting(false);
    void linkTelegram().then((url) => { if (!left) { if (url) setLink(url); else onClose(); } });
    return () => { left = true; };
  }, [open, telegram]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open || !waiting) return;
    const t = setInterval(() => void refresh("connections"), 3000);
    return () => clearInterval(t);
  }, [open, waiting]);
  useEffect(() => {
    if (!waiting || !linked) return;
    setWaiting(false);
    onClose();
    toast.success("Telegram is connected");
  }, [waiting, linked]); // eslint-disable-line react-hooks/exhaustive-deps

  const signIn = async () => {
    setBusy(true);
    if (!(await connectApp(id as Exclude<AppId, "telegram">))) setBusy(false); // otherwise this page is on its way out
  };
  const list = (title: string, items: string[], yes: boolean) => <div><h3 className="mb-2 font-medium">{title}</h3><ul className="space-y-1.5">{items.map((x) => <li key={x} className="flex gap-2.5">{yes ? <Check className="mt-0.5 size-4 shrink-0 text-success" aria-hidden="true" /> : <X className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />}{x}</li>)}</ul></div>;
  return (
    <Dialog open={open} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogHeader><DialogTitle>Connect {app.name}</DialogTitle><DialogDescription>{telegram ? "Telegram opens with a message ready. Press Start there, then come back." : `${owner} asks you to sign in and confirm on its own page.`}</DialogDescription></DialogHeader>
        <div className="space-y-4">{list("Jarvis will be able to", app.can, true)}{list("It won’t", app.wont, false)}</div>
        {waiting && <p role="status" className="flex items-center gap-2.5 rounded-lg bg-muted p-3.5"><Loader className="size-4 shrink-0 animate-spin" aria-hidden="true" />Waiting for you to press Start in Telegram.</p>}
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onClose}>Not now</Button>
          {!telegram ? <Button disabled={busy} onClick={() => void signIn()}>{busy && <Loader className="animate-spin" />}{busy ? `Opening ${owner}` : `Continue with ${owner}`}</Button>
            : link ? <Button asChild><a href={link} target="_blank" rel="noopener noreferrer" onClick={() => setWaiting(true)}>{waiting ? "Open Telegram again" : "Open Telegram"}</a></Button>
            : <Button disabled><Loader className="animate-spin" />Getting your link</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** ask(id) opens the dialog. Put dialog somewhere on the screen. */
export function useConnect() {
  const [id, setId] = useState<AppId>("calendar");
  const [open, setOpen] = useState(false);
  return { ask: (next: AppId) => { setId(next); setOpen(true); }, dialog: <ConnectDialog id={id} open={open} onClose={() => setOpen(false)} /> };
}

/** The button for an app that isn't fully connected, or nothing when it is. */
export function ConnectButton({ c, onClick }: { c: Connection; onClick: () => void }) {
  const { name } = APPS[c.id];
  if (!c.available) return c.connected ? null : <span className="text-muted-foreground">Not available here</span>;
  const label = c.expired ? "Reconnect" : !c.connected ? "Connect" : c.read_only ? "Allow sending" : "";
  return label ? <Button type="button" size="sm" variant={c.connected && !c.expired ? "outline" : "default"} aria-label={label === "Allow sending" ? "Let Jarvis send email you approve" : `${label} ${name}`} onClick={onClick}>{label}</Button> : null;
}
