import { BrainCircuit, Download, Import, Pencil, Plus, Search, SearchX, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { Field, Pick } from "@/components/app/field";
import { MemoryImport } from "@/components/app/memory-import";
import { EmptyState, Page, Rows, Section } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { botOf, editMemory, forget, forgetAll, MAIN, UNDO_TOAST_MS, useStore } from "@/data/store";
import type { Memory as MemoryT, Resource } from "@/data/types";
import { agoInline } from "@/lib/format";
import { download } from "@/lib/download";

const KINDS = [["person", "People"], ["preference", "Preferences"], ["goal", "Goals"], ["fact", "Facts"], ["episode", "Things that happened"]] as const;
const KNOWN: string[] = KINDS.map(([k]) => k);
const NEED: Resource[] = ["bots", "memories"];

export default function Memory() {
  const all = useStore((s) => s.memories);
  const bots = useStore((s) => s.bots);
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const [form, setForm] = useState<{ id?: string; content: string; bot: string } | null>(null);
  const [bringing, setBringing] = useState(false);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const confirm = useConfirm();
  const bot = params.get("bot") ?? "any";
  const shown = useMemo(() => all.filter((m) => (bot === "any" || m.bot_id === bot) && m.content.toLowerCase().includes(q.trim().toLowerCase())), [all, bot, q]);
  const add = () => setForm({ content: "", bot: bot === "any" ? MAIN : bot });
  const remove = (m: MemoryT) => toast("Forgotten", { description: m.content, duration: UNDO_TOAST_MS, action: { label: "Undo", onClick: forget(m.id) } });

  const bring = <Button variant="outline" onClick={() => setBringing(true)}><Import />Import</Button>;

  async function save() {
    const c = form?.content.trim();
    if (!form || !c) return;
    if (!form.id) return void navigate(`/chat?${new URLSearchParams({ q: `Remember this: ${c}`, ...(form.bot === MAIN ? {} : { bot: form.bot }) })}`);
    setBusy(true);
    const ok = await editMemory(form.id, c);
    setBusy(false);
    if (ok) { toast.success("Memory saved"); setForm(null); }
  }

  return (
    <Page title="Memory" need={NEED} width="narrow" description="What your bots have saved from your chats, so you don’t have to repeat yourself. Change or remove anything." actions={<>{bring}<Button onClick={add}><Plus />Add</Button></>}>
      {all.length === 0 ? (
        <EmptyState icon={BrainCircuit} title="Nothing saved yet" action={<><Button onClick={add}><Plus />Add something</Button>{bring}</>}>Say “remember that I’m vegetarian” in a chat, add it here, or import what another assistant knows about you. You’ll see everything Jarvis remembers.</EmptyState>
      ) : (
        <>
          <div className="mb-7 flex flex-wrap gap-2">
            <div className="relative flex-1 basis-56"><Search className="absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden="true" /><Input type="search" className="pl-9" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search memory" aria-label="Search memory" /></div>
            {bots.length > 1 && <Pick aria-label="Bot" value={bot} onChange={(b) => setParams(b === "any" ? {} : { bot: b }, { replace: true })} options={[["any", "Any bot"], ...bots.map((b) => [b.id, b.name] as const)]} />}
          </div>
          {shown.length === 0 && <EmptyState icon={SearchX} title={q ? `Nothing about “${q}”` : `${botOf(bots, bot).name} hasn’t saved anything`} action={<Button variant="outline" onClick={() => { setQ(""); setParams({}, { replace: true }); }}>Show everything</Button>}>Try another word, or look in all bots.</EmptyState>}
          <div className="space-y-9">
            {KINDS.map(([kind, label]) => {
              const list = shown.filter((m) => m.kind === kind || (kind === "fact" && !KNOWN.includes(m.kind)));
              return list.length > 0 && (
                <Section key={kind} title={label}>
                  <Rows>{list.map((m) => (
                    <li key={m.id} className="flex items-center gap-2 py-3 pr-2 pl-4">
                      <div className="min-w-0 flex-1"><p className="text-base [overflow-wrap:anywhere]">{m.content}</p><p className="text-muted-foreground">{botOf(bots, m.bot_id).name}, {agoInline(m.created_at)}</p></div>
                      <Button size="icon-sm" variant="ghost" aria-label={`Edit “${m.content}”`} onClick={() => setForm({ id: m.id, content: m.content, bot: m.bot_id })}><Pencil /></Button>
                      <Button size="icon-sm" variant="ghost" aria-label={`Forget “${m.content}”`} onClick={() => remove(m)}><Trash2 /></Button>
                    </li>
                  ))}</Rows>
                </Section>
              );
            })}
          </div>
          <div className="mt-12 flex flex-wrap items-center gap-2 border-t pt-6">
            <Button variant="outline" onClick={() => { download("jarvis-memory.json", JSON.stringify(all, null, 2), "application/json"); toast.success("Memory downloaded"); }}><Download />Download all</Button>
            <Button variant="ghost" className="text-destructive" disabled={!shown.length} onClick={() => { const who = bot === "any" ? null : botOf(bots, bot).name; const n = all.filter((m) => bot === "any" || m.bot_id === bot).length; confirm.ask({ title: who ? `Forget everything ${who} saved?` : "Forget everything?", body: `This removes ${n} saved ${n === 1 ? "thing" : "things"}. It can’t be undone. Your chats and tasks stay.`, yes: "Forget everything", onYes: () => void forgetAll(bot === "any" ? null : bot).then((done) => done !== null && toast.success("Everything is forgotten")) }); }}>Forget everything</Button>
          </div>
        </>
      )}
      <Dialog open={form !== null} onOpenChange={(o) => !o && setForm(null)}>
        <DialogContent>
          <DialogHeader><DialogTitle>{form?.id ? "Edit memory" : "Add a memory"}</DialogTitle><DialogDescription>{form?.id ? "Write it as a short sentence." : "This starts a chat, so the bot can ask if anything is unclear."}</DialogDescription></DialogHeader>
          {form && (
            <form className="grid gap-5" onSubmit={(e) => { e.preventDefault(); void save(); }}>
              <Field label="What to remember">{(p) => <Textarea {...p} autoFocus maxLength={500} value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} placeholder="I’m vegetarian and allergic to peanuts." />}</Field>
              {!form.id && bots.length > 1 && <Field label="Which bot remembers it">{(p) => <Pick {...p} className="w-full" value={form.bot} onChange={(b) => setForm({ ...form, bot: b })} options={bots.map((b) => [b.id, b.name] as const)} />}</Field>}
              <DialogFooter><Button type="button" variant="outline" onClick={() => setForm(null)}>Cancel</Button><Button type="submit" disabled={busy || !form.content.trim()}>{form.id ? "Save" : "Tell the bot"}</Button></DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
      {bringing && <MemoryImport onClose={() => setBringing(false)} />}
      {confirm.dialog}
    </Page>
  );
}
