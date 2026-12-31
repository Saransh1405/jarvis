import { Copy, Loader } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Field } from "@/components/app/field";
import { Badge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { readImport, saveImport } from "@/data/store";
import type { FoundFact } from "@/lib/api";
import { plural } from "@/lib/format";

const MAX_PASTE = 20_000;
const PROMPT = `List everything you know or remember about me, from your saved memories and our past chats. Write one fact per line, as short sentences. Cover:
- who I am, where I live and what I do
- the people in my life and how I know them
- what I like and dislike, and how I want you to answer me
- my projects, plans and goals
- anything else you keep in mind when you help me
Keep names, numbers and dates exactly. Only list what I told you, and don't guess. Leave out passwords and card, bank or ID numbers.`;

type Row = FoundFact & { on: boolean; replace: boolean };

/** Paste what another assistant knows, check each fact, save the ticked ones. */
export function MemoryImport({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState("");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [leftOut, setLeftOut] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const change = (i: number, patch: Partial<Row>) => { setRows((all) => all!.map((r, n) => (n === i ? { ...r, ...patch } : r))); setError(""); };
  const picked = rows?.filter((r) => r.on && r.content.trim()) ?? [];
  const open = rows?.filter((r) => !r.known) ?? [];
  const all = open.length > 0 && open.every((r) => r.on);

  async function work(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (rows ? !picked.length : !text.trim()) return setError(rows ? "Tick at least one fact." : "Paste the other assistant’s answer first.");
    if (text.length > MAX_PASTE) return setError(`That’s too long. Paste at most ${MAX_PASTE.toLocaleString()} characters at a time, so nothing is lost.`);
    setBusy(true);
    try {
      if (!rows) {
        const got = await readImport(text);
        setLeftOut(got.left_out);
        setRows(got.facts.map((f) => ({ ...f, on: !f.known && !f.private && !f.like, replace: false })));
      } else {
        const r = await saveImport(picked.map((p) => ({ content: p.content.trim(), kind: p.kind, replaces: p.replace && p.like_id ? p.like_id : null })));
        const rest = [r.known && `${r.known} already saved`, r.refused && `${r.refused} left out, because they looked like a password or ID number`].filter(Boolean).join(", ");
        toast.success(r.saved ? `${plural(r.saved, "fact")} saved` : "Nothing new to save", rest ? { description: `${rest}.` } : undefined);
        onClose();
        return;
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Try again.");
    }
    setBusy(false);
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-2xl">
        <form className="grid grid-cols-1 gap-5" noValidate onSubmit={(e) => void work(e)}>
          {!rows ? (
            <>
              <DialogHeader><DialogTitle>Bring your memory</DialogTitle><DialogDescription>Move what ChatGPT, Claude, Gemini or another assistant knows about you. You check every fact before it’s saved.</DialogDescription></DialogHeader>
              <div className="grid gap-2">
                <div className="flex items-center justify-between gap-3"><p className="font-medium">1. Send this to your other assistant</p><Button type="button" size="sm" variant="outline" onClick={() => void navigator.clipboard.writeText(PROMPT).then(() => toast.success("Copied"), () => toast.error("Your browser blocked copying"))}><Copy />Copy</Button></div>
                <p className="max-h-36 overflow-y-auto rounded-md bg-muted p-3 whitespace-pre-line text-muted-foreground" tabIndex={0} aria-label="The words to send">{PROMPT}</p>
              </div>
              <Field label="2. Paste its answer here" error={error} hint="Reading it uses one message from your plan. The text itself isn’t kept.">{(p) => <Textarea {...p} rows={8} className="max-h-72 min-h-40" disabled={busy} value={text} onChange={(e) => { setText(e.target.value); setError(""); }} />}</Field>
            </>
          ) : (
            <>
              <DialogHeader><DialogTitle>Check what to save</DialogTitle><DialogDescription>Only the ticked facts are saved, to Jarvis. Your other bots won’t see them. Click a fact to change its words.{leftOut > 0 && ` ${plural(leftOut, "part")} that looked like a password, card or ID number ${leftOut === 1 ? "was" : "were"} left out.`}</DialogDescription></DialogHeader>
              <div className="overflow-hidden rounded-md border">
                <label className="flex cursor-pointer items-center gap-3 border-b bg-muted px-3 py-2.5 font-medium"><Checkbox checked={all} disabled={!open.length || busy} onCheckedChange={(on) => setRows(rows.map((r) => (r.known ? r : { ...r, on: on === true })))} />All<span className="ml-auto font-normal text-muted-foreground">{picked.length} of {rows.length} ticked</span></label>
                <ul className="max-h-[50dvh] divide-y overflow-y-auto">
                  {rows.map((r, i) => (
                    <li key={i} className="flex items-start gap-3 px-3 py-2.5">
                      <Checkbox className="mt-2" aria-label={`Save “${r.content}”`} checked={r.on} disabled={r.known || busy} onCheckedChange={(on) => change(i, { on: on === true })} />
                      <div className="min-w-0 flex-1">
                        {r.known ? <p className="py-1 text-muted-foreground [overflow-wrap:anywhere]">{r.content}</p>
                          : <Textarea aria-label={`Fact ${i + 1}`} rows={1} maxLength={500} disabled={busy} className="min-h-0 resize-none border-transparent bg-transparent px-2 py-1 shadow-none hover:border-input" value={r.content} onChange={(e) => change(i, { content: e.target.value })} />}
                        {(r.known || r.private) && <span className="mt-1 flex gap-2 pl-2">{r.known && <Badge>Already saved</Badge>}{r.private && !r.known && <Badge>{r.on ? "Private" : "Private, so not ticked"}</Badge>}</span>}
                        {r.like && (
                          <div className="mt-1 pl-2 text-muted-foreground">
                            <p className="[overflow-wrap:anywhere]">Close to what’s saved: “{r.like}”</p>
                            {r.on && <label className="mt-1.5 flex w-fit cursor-pointer items-center gap-2 text-foreground"><Checkbox checked={r.replace} disabled={busy} onCheckedChange={(on) => change(i, { replace: on === true })} />Replace the saved one</label>}
                          </div>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
              {error && <p role="alert" className="text-destructive">{error}</p>}
            </>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={rows ? () => { setRows(null); setError(""); } : onClose}>{rows ? "Back" : "Cancel"}</Button>
            <Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}{!rows ? (busy ? "Finding the facts" : "Find the facts") : picked.length ? `Save ${plural(picked.length, "fact")}` : "Save"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
