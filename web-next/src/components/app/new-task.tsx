import { Loader } from "lucide-react";
import { createContext, useContext, useState, type FormEvent, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { createTask, MAIN, useStore } from "@/data/store";
import { Field, Pick } from "./field";
import { BotAvatar } from "./status";

/** Starts a task and says so. Gives back its id, or null when it didn't start. */
export function useStartTask() {
  const navigate = useNavigate();
  return async (request: string, botId = MAIN): Promise<string | null> => {
    const t = await createTask(request, botId);
    if (!t) return null;
    toast.success("Task started", { description: "It runs in the background. If it needs you, it shows up on Home.", action: { label: "Watch", onClick: () => navigate(`/tasks/${t.id}`) } });
    return t.id;
  };
}

const Ctx = createContext<(o?: { bot?: string; text?: string }) => void>(() => {});
/** Opens the New task box from anywhere. */
export const useNewTask = () => useContext(Ctx);

const IDEAS = ["Compare three running shoes under ₹8,000", "Write to Nisha about the signed contract", "Book 30 minutes with Nisha this week"];

export function NewTaskProvider({ children }: { children: ReactNode }) {
  const bots = useStore((s) => s.bots);
  const start = useStartTask();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [bot, setBot] = useState(MAIN);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!text.trim()) return setError("Say what you’d like done.");
    setBusy(true);
    const id = await start(text.trim(), bot);
    setBusy(false);
    if (id) setOpen(false);
  }
  return (
    <Ctx.Provider value={(o) => { setText(o?.text ?? ""); setBot(o?.bot ?? MAIN); setError(""); setOpen(true); }}>
      {children}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>New task</DialogTitle>
            <DialogDescription>It runs in the background and asks you before it sends, books or buys anything.</DialogDescription>
          </DialogHeader>
          <form onSubmit={submit} className="grid gap-5" noValidate>
            <Field label="What should get done?" error={error}>
              {(p) => <Textarea {...p} autoFocus rows={4} className="min-h-28" value={text} maxLength={2000} placeholder="Include any dates, limits or names that matter" onChange={(e) => { setText(e.target.value); setError(""); }} onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void submit(e); }} />}
            </Field>
            {!text && (
              <div className="-mt-2 flex flex-wrap gap-2">
                {IDEAS.map((i) => <button key={i} type="button" onClick={() => { setText(i); setError(""); }} className="min-h-8 rounded-md bg-secondary px-2.5 py-1 text-left text-xs hover:brightness-[0.97] dark:hover:brightness-110">{i}</button>)}
              </div>
            )}
            {bots.length > 1 && (
              <Field label="Who does it">
                {(p) => <Pick {...p} className="w-full" value={bot} onChange={setBot} options={bots.map((b) => [b.id, <span key={b.id} className="flex items-center gap-2"><BotAvatar bot={b} size="sm" />{b.name}{b.paused && " (paused)"}</span>] as const)} />}
              </Field>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}Start task</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </Ctx.Provider>
  );
}
