import { Ellipsis, Lightbulb, Loader, Repeat } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Rows, Section } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { acceptSuggestion, dismissSuggestion, useStore } from "@/data/store";
import type { Suggestion } from "@/data/types";

const ABOUT: Record<Suggestion["topic"], string> = { email: "about email", calendar: "about your calendar", tasks: "about failed tasks", routine: "for routines" };

function Row({ s }: { s: Suggestion }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const routine = s.topic === "routine";
  const Icon = routine ? Repeat : Lightbulb;
  const yes = async () => {
    setBusy(true);
    const to = await acceptSuggestion(s.id);
    setBusy(false);
    if (!to) return;
    toast.success(routine ? "Routine added" : "Task started");
    navigate(to);
  };
  const less = () => void dismissSuggestion(s.id, true).then((ok) => ok && toast.success(`No more suggestions ${ABOUT[s.topic]} for a month`));
  return (
    <li className="flex gap-3.5 p-4 sm:p-5">
      <Icon className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <h3 className="text-base font-medium [overflow-wrap:anywhere]">{s.title}</h3>
        <p className="mt-0.5 max-w-[60ch] [overflow-wrap:anywhere]">{s.text}</p>
        <p className="mt-1.5 max-w-[60ch] whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{routine ? "It would run" : "Jarvis would do this"}: “{s.request}”</p>
        <div className="mt-3.5 flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={busy} onClick={() => void yes()}>{busy && <Loader className="animate-spin" />}{routine ? "Add routine" : "Yes, do it"}</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void dismissSuggestion(s.id)}>Dismiss</Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" disabled={busy} aria-label={`More for “${s.title}”`}><Ellipsis /></Button></DropdownMenuTrigger>
            <DropdownMenuContent align="start"><DropdownMenuItem onSelect={less}>Less of this</DropdownMenuItem></DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </li>
  );
}

/** What Jarvis offers to do. Nothing starts without a yes. */
export function Suggestions() {
  const list = useStore((s) => s.suggestions);
  return list.length > 0 && <Section title="Jarvis can help with"><Rows>{list.map((s) => <Row key={s.id} s={s} />)}</Rows></Section>;
}
