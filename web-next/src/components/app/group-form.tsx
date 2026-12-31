import { Loader } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { saveGroup, useStore } from "@/data/store";
import type { Chat } from "@/data/types";
import { Field } from "./field";
import { BotAvatar } from "./status";

const LEAST = 2;
const MOST = 6;

/** Make a group chat, or change the name and bots of one. Mount it when it opens, so it starts from what is saved. */
export function GroupForm({ group, onClose, onSaved }: { group?: Chat; onClose: () => void; onSaved: (id: string) => void }) {
  const bots = useStore((s) => s.bots);
  const [name, setName] = useState(group?.title ?? "");
  const [picked, setPicked] = useState<string[]>(group?.group ?? []);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const full = picked.length >= MOST;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (picked.length < LEAST) return setError(`Pick at least ${LEAST} bots.`);
    setBusy(true);
    try {
      onSaved(await saveGroup(group?.id ?? null, name.trim(), picked));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Try again.");
      setBusy(false);
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{group ? "Change this group chat" : "New group chat"}</DialogTitle>
          <DialogDescription>Bots you name in a message answer in that order. If you name none, the one that fits best answers. What they remember from your private chats stays there.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-5" noValidate>
          {bots.length < LEAST ? <p>You need at least {LEAST} bots for a group chat. Make another one in Bots first.</p> : (
            <fieldset aria-describedby="group-bots-note">
              <legend className="mb-1.5 font-medium">Bots</legend>
              <ul className="max-h-72 divide-y overflow-y-auto rounded-lg border">
                {bots.map((b) => {
                  const on = picked.includes(b.id);
                  const off = !on && full;
                  return (
                    <li key={b.id}>
                      <label className={`flex items-center gap-3 px-3 py-2.5 ${off ? "opacity-50" : "cursor-pointer hover:bg-accent"}`}>
                        <Checkbox checked={on} disabled={off} onCheckedChange={(c) => { setError(""); setPicked(c ? [...picked, b.id] : picked.filter((x) => x !== b.id)); }} />
                        <BotAvatar bot={b} size="sm" />
                        <span className="min-w-0"><span className="block truncate font-medium">{b.name}</span><span className="line-clamp-1 text-xs text-muted-foreground">{b.paused ? "Paused" : b.job || "Your main assistant"}</span></span>
                      </label>
                    </li>
                  );
                })}
              </ul>
              <p id="group-bots-note" role={error ? "alert" : undefined} className={`mt-1.5 text-xs ${error ? "text-destructive" : "text-muted-foreground"}`}>{error || `${picked.length} picked. A group can have ${LEAST} to ${MOST}.`}</p>
            </fieldset>
          )}
          <Field label="Name" hint={group ? undefined : "You can leave this empty."}>{(p) => <Input {...p} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />}</Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy || bots.length < LEAST}>{busy && <Loader className="animate-spin" />}{group ? "Save" : "Make group chat"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
