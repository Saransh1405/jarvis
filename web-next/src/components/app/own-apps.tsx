import { Loader, Plug, Plus, RefreshCw, TriangleAlert } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { Field } from "@/components/app/field";
import { Rows, Section } from "@/components/app/page";
import { Badge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { MAIN, useStore } from "@/data/store";
import { addOwnApp, chooseOwnTools, fetchOwnApps, refreshOwnApp, rememberOwnApp, removeOwnApp, startOwnApp, type NewOwnApp, type OwnApp, type OwnApps } from "@/lib/api";
import { plural } from "@/lib/format";

const ON_SERVER = "main"; // the main bot's name there, see python/jarvis_ai/apps/own.py
const why = (e: unknown) => (e instanceof Error ? e.message : "That didn’t work.");
const plain = { autoComplete: "off", autoCapitalize: "none", spellCheck: false } as const;
const BLANK: NewOwnApp = { name: "", url: "", key: "", client_id: "", client_secret: "" };

function AddDialog({ redirect, onDone, onClose }: { redirect: string; onDone: (app: OwnApp) => void; onClose: () => void }) {
  const [form, setForm] = useState(BLANK);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const edit = (next: Partial<NewOwnApp>) => { setForm({ ...form, ...next }); setError(""); };
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try { onDone(await addOwnApp(form)); } catch (err) { setError(why(err)); setBusy(false); }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader><DialogTitle>Add your own app</DialogTitle><DialogDescription>Any app with an MCP server. Add only apps you trust: whatever a bot sends to one, its owner can read.</DialogDescription></DialogHeader>
          <Field label="Name">{(p) => <Input {...p} {...plain} required maxLength={40} value={form.name} onChange={(e) => edit({ name: e.target.value })} />}</Field>
          <Field label="MCP server address" hint="From the app’s help pages.">{(p) => <Input {...p} {...plain} required inputMode="url" placeholder="https://mcp.example.com/mcp" value={form.url} onChange={(e) => edit({ url: e.target.value })} />}</Field>
          <Field label="Key or token" hint="Only if the app gives you one instead of a sign-in page.">{(p) => <Input {...p} {...plain} type="password" autoComplete="new-password" value={form.key} onChange={(e) => edit({ key: e.target.value })} />}</Field>
          <details>
            <summary className="cursor-pointer font-medium">The app asks for a client ID</summary>
            <div className="mt-3 grid gap-4">
              <p className="text-muted-foreground [overflow-wrap:anywhere]">Register Jarvis in the app’s developer settings with this return address: <code className="text-foreground">{redirect}</code></p>
              <Field label="Client ID">{(p) => <Input {...p} {...plain} value={form.client_id} onChange={(e) => edit({ client_id: e.target.value })} />}</Field>
              <Field label="Client secret">{(p) => <Input {...p} {...plain} type="password" autoComplete="new-password" value={form.client_secret} onChange={(e) => edit({ client_secret: e.target.value })} />}</Field>
            </div>
          </details>
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={busy} onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}Add app</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ToolsDialog({ app, mostOn, onSaved, onClose }: { app: OwnApp; mostOn: number; onSaved: (app: OwnApp) => void; onClose: () => void }) {
  const bots = useStore((s) => s.bots);
  const [tools, setTools] = useState(app.tools);
  const [chosen, setChosen] = useState(app.bots.map((b) => (b === ON_SERVER ? MAIN : b)));
  const [busy, setBusy] = useState(false);
  const set = (name: string, next: { on?: boolean; looks_only?: boolean }) => setTools(tools.map((t) => (t.name === name ? { ...t, ...next } : t)));
  const on = tools.filter((t) => t.on).length;
  async function save() {
    setBusy(true);
    try {
      onSaved(await chooseOwnTools(app.id, tools.map(({ name, version, on, looks_only }) => ({ name, version, on, looks_only })), chosen.map((b) => (b === MAIN ? ON_SERVER : b))));
      toast.success("Saved");
    } catch (e) { toast.error(why(e)); setBusy(false); }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader><DialogTitle>What may bots use in {app.name}?</DialogTitle><DialogDescription>Turn on the tools you want. Tick “only looks things up” only if you are sure: those run without asking. The others ask you every time.</DialogDescription></DialogHeader>
        {tools.length === 0 ? <p className="text-muted-foreground">This app offers no tools.</p> : (
          <ul className="divide-y rounded-md border">
            {tools.map((t) => (
              <li key={t.name} className="p-3">
                <div className="flex items-start gap-3">
                  <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                    <p className="font-medium">{t.name}{t.before !== null && <Badge className="ml-2 bg-destructive-soft text-destructive">Changed</Badge>}</p>
                    <p className="line-clamp-4 text-muted-foreground">{t.description || "The app doesn’t describe it."}</p>
                    {t.before !== null && <p className="mt-1 text-xs text-muted-foreground">It said before: {t.before || "nothing"}</p>}
                  </div>
                  <Switch aria-label={`Use ${t.name}`} checked={t.on} onCheckedChange={(v) => set(t.name, { on: v, looks_only: v && t.looks_only })} />
                </div>
                {t.on && <label className="mt-2 flex w-fit cursor-pointer items-center gap-2"><Checkbox checked={t.looks_only} onCheckedChange={(v) => set(t.name, { looks_only: v === true })} />Only looks things up</label>}
              </li>
            ))}
          </ul>
        )}
        <fieldset>
          <legend className="mb-1.5 font-medium">Bots that may use it</legend>
          <div className="max-h-44 divide-y overflow-y-auto rounded-md border">
            {bots.map((b) => (
              <label key={b.id} className="flex cursor-pointer items-center gap-3 px-3 py-2.5 hover:bg-muted">
                <Checkbox checked={chosen.includes(b.id)} onCheckedChange={(v) => setChosen(v === true ? [...chosen, b.id] : chosen.filter((x) => x !== b.id))} />
                <span className="min-w-0 truncate">{b.name}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <DialogFooter>
          {on > mostOn && <p role="alert" className="mr-auto text-destructive">Turn on at most {mostOn}.</p>}
          <Button variant="outline" disabled={busy} onClick={onClose}>Cancel</Button>
          <Button disabled={busy || on > mostOn} onClick={() => void save()}>{busy && <Loader className="animate-spin" />}Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const about = (a: OwnApp) => {
  const on = a.tools.filter((t) => t.on).length;
  if (a.status === null) return `Sign in at ${a.signs_in_at} to finish.`;
  if (a.status === "expired") return "The sign-in ended. Connect it again.";
  if (a.tools.some((t) => t.before !== null)) return "A tool changed and is stopped. Look at it.";
  if (!on) return "No tool is turned on yet.";
  return `${plural(on, "tool")} on${a.bots.length ? "" : ". No bot may use it yet."}`;
};

/** Apps added by address. Nothing is shown when the server has this off. */
export function OwnAppsSection() {
  const [list, setList] = useState<OwnApps | null>(null);
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<OwnApp | null>(null);
  const [busy, setBusy] = useState("");
  const confirm = useConfirm();
  const load = () => fetchOwnApps().then(setList, () => setList(null));
  useEffect(() => { void load(); }, []);
  if (!list?.apps) return null;

  const signIn = async (a: OwnApp) => {
    setBusy(a.id);
    try { const { url } = await startOwnApp(a.id); rememberOwnApp(a.id, a.name); window.location.assign(url); }
    catch (e) { toast.error(why(e)); setBusy(""); }
  };
  const refresh = async (a: OwnApp) => {
    setBusy(a.id);
    try { setOpen(await refreshOwnApp(a.id)); void load(); } catch (e) { toast.error(why(e)); }
    setBusy("");
  };
  const remove = (a: OwnApp) => confirm.ask({
    title: `Remove ${a.name}?`, body: "Your bots can’t use it any more. Jarvis forgets its address, its tools and your sign-in.", yes: "Remove", no: "Keep it",
    onYes: () => void removeOwnApp(a.id).then(load, (e: unknown) => toast.error(why(e))),
  });
  const added = (a: OwnApp) => { setAdding(false); void load(); if (a.status === "active") setOpen(a); else void signIn(a); };

  return (
    <Section title="Your own apps" className="mt-10">
      <p className="mb-3 text-muted-foreground">Connect any app that has an MCP server. You choose what bots may use, and anything that changes something waits for your yes.</p>
      {list.apps.length > 0 && (
        <Rows>
          {list.apps.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:p-5">
              <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-secondary"><Plug className="size-5" aria-hidden="true" /></span>
              <div className="min-w-0 flex-1 basis-56"><h3 className="flex flex-wrap items-center gap-2 text-base font-semibold [overflow-wrap:anywhere]">{a.name}{a.status === "expired" && <Badge className="bg-destructive-soft text-destructive"><TriangleAlert aria-hidden="true" />Needs reconnecting</Badge>}</h3><p className="text-muted-foreground [overflow-wrap:anywhere]">{about(a)}</p></div>
              <div className="flex flex-wrap items-center gap-2">
                {a.status !== "active" ? <Button size="sm" disabled={busy === a.id} onClick={() => void signIn(a)}>Connect</Button> : <>
                  <Button variant="outline" size="sm" onClick={() => setOpen(a)}>Choose tools</Button>
                  <Button variant="ghost" size="icon" aria-label={`Read ${a.name}’s tools again`} disabled={busy === a.id} onClick={() => void refresh(a)}><RefreshCw className={busy === a.id ? "animate-spin" : ""} /></Button>
                </>}
                <Button variant="outline" size="sm" aria-label={`Remove ${a.name}`} onClick={() => remove(a)}>Remove</Button>
              </div>
            </li>
          ))}
        </Rows>
      )}
      <div className="mt-3"><Button size="sm" onClick={() => setAdding(true)}><Plus />Add an app</Button></div>
      {adding && <AddDialog redirect={list.redirect_uri} onDone={added} onClose={() => setAdding(false)} />}
      {open && <ToolsDialog key={open.id + open.tools.map((t) => t.version).join()} app={open} mostOn={list.most_on} onSaved={() => { setOpen(null); void load(); }} onClose={() => setOpen(null)} />}
      {confirm.dialog}
    </Section>
  );
}
