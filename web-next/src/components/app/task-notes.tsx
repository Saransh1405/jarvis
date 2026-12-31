import { Loader } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Field } from "@/components/app/field";
import { Section } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { addNote, isOver } from "@/data/store";
import type { Task } from "@/data/types";

/** Change or add something while the task is going. */
export function TaskNotes({ task: t }: { task: Task }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const going = !isOver(t);
  const notes = t.notes ?? [];
  if (!going && !notes.length) return null;
  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !text.trim()) return;
    setBusy(true);
    if (await addNote(t.id, text.trim())) setText("");
    setBusy(false);
  };
  const when = t.status === "waiting" ? "after you answer the request above" : t.status === "watching" ? t.watching ? "when the reply comes" : "when the other bot has finished" : "before the next step";
  return (
    <Section title={going ? "Change or add something" : "What you added"}>
      {notes.length > 0 && <ul className="mb-4 space-y-2">{notes.map((n, i) => <li key={i} className="[overflow-wrap:anywhere]">{n.text}{going && !n.read && <span className="text-muted-foreground"> · not read yet</span>}</li>)}</ul>}
      {going && (
        <form onSubmit={(e) => void send(e)} className="grid justify-items-start gap-3">
          <Field className="w-full" label="What should be different?" hint={`Jarvis reads this ${when}. What’s already sent or booked stays that way.`}>{(p) => <Textarea {...p} rows={2} maxLength={1000} disabled={busy} value={text} onChange={(e) => setText(e.target.value)} placeholder="Make it shorter, and leave out the prices" />}</Field>
          <Button type="submit" variant="outline" disabled={busy || !text.trim()}>{busy && <Loader className="animate-spin" />}Send to the task</Button>
        </form>
      )}
    </Section>
  );
}
