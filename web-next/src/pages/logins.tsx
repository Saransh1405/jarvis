import { FileUp, KeyRound, Loader, LockKeyhole, Pencil, Plus, Trash2, TriangleAlert } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { Field, Pick } from "@/components/app/field";
import { EmptyState, Page, Rows, Section } from "@/components/app/page";
import { Badge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { deleteVault, importLogins, saveVault, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import type { KeySend, VaultItem, VaultKind } from "@/lib/api";
import { readLogins, type FoundLogin } from "@/lib/csv-logins";
import { agoInline, plural } from "@/lib/format";

const NEED: Resource[] = ["vault", "bots"];
const ABOUT = "Your bots can use these without ever seeing the password or key. Each one works only on its own website.";
const SENDS: [KeySend, string][] = [["bearer", "Bearer token (most common)"], ["header", "In a header"], ["query", "In the address"], ["basic", "Username and password (Basic)"]];
const SEARCH_FROM = 8;
const why = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong. Try again.");

/** Which bots may use it. None is fine: then it is only kept. */
function BotChoice({ value, onChange }: { value: string[]; onChange: (bots: string[]) => void }) {
  const bots = useStore((s) => s.bots);
  return (
    <fieldset className="grid gap-1.5">
      <legend className="mb-1.5 font-medium">Bots that may use it</legend>
      <div className="max-h-44 divide-y overflow-y-auto rounded-md border">
        {bots.map((b) => (
          <label key={b.id} className="flex cursor-pointer items-center gap-3 px-3 py-2.5 hover:bg-muted">
            <Checkbox checked={value.includes(b.id)} onCheckedChange={(on) => onChange(on === true ? [...value, b.id] : value.filter((x) => x !== b.id))} />
            <span className="min-w-0 truncate">{b.name}</span>
          </label>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">{value.length ? "They ask you before they sign in or change anything, unless you turn that off for sign-ins on the bot’s page." : "No bot can use it until you choose one."}</p>
    </fieldset>
  );
}

type Form = { item: VaultItem | null; kind: VaultKind; name: string; address: string; username: string; secret: string; send: KeySend; field: string; bots: string[] };
const blank = (kind: VaultKind): Form => ({ item: null, kind, name: "", address: "", username: "", secret: "", send: "bearer", field: "", bots: [] });

function EditDialog({ start, onClose }: { start: Form; onClose: () => void }) {
  const [form, setForm] = useState(start);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const edit = (patch: Partial<Form>) => { setForm((f) => ({ ...f, ...patch })); setError(""); };
  const login = form.kind === "login";
  const named = form.send === "header" || form.send === "query";
  // Not this site's own sign-in, so password managers should neither fill it in nor offer to save it.
  const plain = { autoComplete: "off", autoCapitalize: "none", spellCheck: false, "data-1p-ignore": true, "data-lpignore": "true", "data-bwignore": true } as const;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!form.address.trim()) return setError("Enter the website’s address.");
    if (!form.item && !form.secret) return setError(login ? "Enter the password." : "Enter the key.");
    setBusy(true);
    try {
      const { item, ...rest } = form;
      const host = form.address.trim().replace(/^https?:\/\/(www\.)?/i, "").split("/")[0]!;
      await saveVault(item?.id ?? null, { ...rest, name: form.name.trim() || host, address: form.address.trim() });
      toast.success(login ? "Login saved" : "API key saved");
      onClose();
    } catch (err) {
      setError(why(err));
      setBusy(false);
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto">
        <form className="grid gap-5" noValidate onSubmit={(e) => void submit(e)}>
          <DialogHeader><DialogTitle>{form.item ? `Change ${form.item.name}` : login ? "Add a login" : "Add an API key"}</DialogTitle><DialogDescription>It’s kept encrypted and never shown again, to you or to a bot.</DialogDescription></DialogHeader>
          <Field label={login ? "Sign-in page" : "API address"} hint={login ? "The page with the password box. It’s only ever filled in on this website." : "Where the service’s API starts, from its documentation. The key is only sent there."}>{(p) => <Input {...p} {...plain} inputMode="url" placeholder={login ? "https://example.com/login" : "https://api.example.com"} value={form.address} onChange={(e) => edit({ address: e.target.value })} />}</Field>
          <Field label="Name" hint="What you and your bots call it. Leave empty to use the website.">{(p) => <Input {...p} {...plain} maxLength={80} value={form.name} onChange={(e) => edit({ name: e.target.value })} />}</Field>
          {!login && <Field label="How it’s sent" hint="The service’s documentation says this.">{(p) => <Pick {...p} className="w-full" value={form.send} onChange={(v) => edit({ send: v as KeySend })} options={SENDS} />}</Field>}
          {!login && named && <Field label={form.send === "header" ? "Header name" : "Name in the address"}>{(p) => <Input {...p} {...plain} maxLength={60} placeholder={form.send === "header" ? "X-API-Key" : "api_key"} value={form.field} onChange={(e) => edit({ field: e.target.value })} />}</Field>}
          {(login || form.send === "basic") && <Field label={login ? "Username or email" : "Username"} hint={login ? undefined : "Leave empty if the service has none."}>{(p) => <Input {...p} {...plain} maxLength={190} value={form.username} onChange={(e) => edit({ username: e.target.value })} />}</Field>}
          <Field label={login ? "Password" : "API key"} hint={form.item ? "Leave empty to keep the saved one." : undefined}>{(p) => <Input {...p} {...plain} type="password" autoComplete="new-password" maxLength={4000} value={form.secret} onChange={(e) => edit({ secret: e.target.value })} />}</Field>
          <BotChoice value={form.bots} onChange={(bots) => edit({ bots })} />
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter><Button type="button" variant="outline" disabled={busy} onClick={onClose}>Cancel</Button><Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}Save</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ImportDialog({ found, onClose }: { found: { logins: FoundLogin[]; skipped: number }; onClose: () => void }) {
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const [find, setFind] = useState("");
  const [bots, setBots] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const want = find.trim().toLowerCase();
  const shown = found.logins.map((l, i) => [l, i] as const).filter(([l]) => !want || `${l.name} ${l.host} ${l.username}`.toLowerCase().includes(want));
  const all = shown.length > 0 && shown.every(([, i]) => picked.has(i));
  const set = (ids: number[], on: boolean) => { setPicked((old) => { const next = new Set(old); ids.forEach((i) => (on ? next.add(i) : next.delete(i))); return next; }); setError(""); };

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!picked.size) return setError("Tick at least one login.");
    setBusy(true);
    try {
      const r = await importLogins(found.logins.filter((_, i) => picked.has(i)), bots);
      const parts = [r.added && `${r.added} added`, r.updated && `${r.updated} updated`, r.skipped && `${r.skipped} couldn’t be saved`].filter(Boolean).join(", ");
      toast.success("Logins imported", { description: `${parts}. Now delete the CSV file: anyone who opens it can read your passwords.`, duration: 15_000 });
      onClose();
    } catch (err) {
      setError(why(err));
      setBusy(false);
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto">
        <form className="grid grid-cols-1 gap-5" onSubmit={(e) => void submit(e)}>
          <DialogHeader><DialogTitle>Choose what to import</DialogTitle><DialogDescription>{plural(found.logins.length, "login")} found. Only the ones you tick are sent to Jarvis.{found.skipped > 0 && ` ${plural(found.skipped, "entry", "entries")} without a website or password ${found.skipped === 1 ? "was" : "were"} left out.`}</DialogDescription></DialogHeader>
          <div className="min-w-0">
            {found.logins.length > SEARCH_FROM && <Input aria-label="Search these logins" placeholder="Search" value={find} onChange={(e) => setFind(e.target.value)} className="mb-2" />}
            <div className="overflow-hidden rounded-md border">
              <label className="flex cursor-pointer items-center gap-3 border-b bg-muted px-3 py-2.5 font-medium"><Checkbox checked={all} disabled={!shown.length} onCheckedChange={(on) => set(shown.map(([, i]) => i), on === true)} />{want ? "All that match" : "All"}<span className="ml-auto font-normal text-muted-foreground">{picked.size} ticked</span></label>
              <div className="max-h-64 divide-y overflow-y-auto">
                {shown.map(([l, i]) => (
                  <label key={i} className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-muted">
                    <Checkbox checked={picked.has(i)} onCheckedChange={(on) => set([i], on === true)} />
                    <span className="min-w-0"><span className="block truncate font-medium">{l.name}</span><span className="block truncate text-xs text-muted-foreground">{[l.name !== l.host && l.host, l.username].filter(Boolean).join(" · ") || "No username"}</span></span>
                  </label>
                ))}
                {!shown.length && <p className="px-3 py-4 text-muted-foreground">Nothing matches.</p>}
              </div>
            </div>
          </div>
          <BotChoice value={bots} onChange={setBots} />
          {error && <p role="alert" className="text-destructive">{error}</p>}
          <DialogFooter><Button type="button" variant="outline" disabled={busy} onClick={onClose}>Cancel</Button><Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}{picked.size ? `Import ${plural(picked.size, "login")}` : "Import"}</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function Logins() {
  const vault = useStore((s) => s.vault);
  const bots = useStore((s) => s.bots);
  const confirm = useConfirm();
  const [form, setForm] = useState<Form | null>(null);
  const [found, setFound] = useState<{ logins: FoundLogin[]; skipped: number } | null>(null);
  const [find, setFind] = useState("");
  const file = useRef<HTMLInputElement>(null);

  async function open(f: File | undefined) {
    if (!f) return;
    try {
      if (f.size > 5_000_000) throw new Error("This file is too large to be a list of passwords.");
      const got = readLogins(await f.text());
      if (!got.logins.length) throw new Error("There are no logins with a website and a password in this file.");
      setFound(got);
    } catch (e) {
      toast.error("That file couldn’t be used", { description: why(e) });
    }
  }
  if (vault && !vault.set_up) return <Page title="Logins" need={NEED} description={ABOUT}><EmptyState icon={LockKeyhole} title="Saving logins isn’t set up on this server">You can still sign in to a site yourself on the Browser page, and your bots stay signed in there.</EmptyState></Page>;

  const items = vault?.items ?? [];
  const of = (kind: VaultKind) => items.filter((i) => i.kind === kind);
  const want = find.trim().toLowerCase();
  const who = (i: VaultItem) => { const names = bots.filter((b) => i.bots.includes(b.id)).map((b) => b.name); return names.length ? `For ${names.join(", ")}` : "No bot may use it yet"; };
  const change = (i: VaultItem) => setForm({ item: i, kind: i.kind, name: i.name, address: i.url, username: i.username, secret: "", send: i.send || "bearer", field: i.field, bots: i.bots });
  const remove = (i: VaultItem) => confirm.ask({
    title: `Delete ${i.name}?`, yes: "Delete", no: "Keep it",
    body: i.kind === "login" ? "Your bots can’t sign in with it any more. Sites where they are already signed in stay signed in until you sign out on the Browser page." : "Your bots can’t use this service any more. To end the key itself, delete it at the service too.",
    onYes: () => void deleteVault([i.id]).then((ok) => ok && toast.success(`${i.name} is deleted`)),
  });
  const list = (kind: VaultKind) => (
    <Rows>
      {of(kind).filter((i) => !want || kind === "key" || `${i.name} ${i.host} ${i.username}`.toLowerCase().includes(want)).map((i) => (
        <li key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4">
          <div className="min-w-0 flex-1 basis-56">
            <h3 className="flex flex-wrap items-center gap-2 font-semibold [overflow-wrap:anywhere]">{i.name}{i.broken && <Badge className="bg-destructive-soft text-destructive"><TriangleAlert aria-hidden="true" />Enter it again</Badge>}</h3>
            <p className="text-muted-foreground [overflow-wrap:anywhere]">{[i.name !== i.host && i.host, i.username].filter(Boolean).join(" · ")}</p>
            <p className="mt-0.5 text-xs text-muted-foreground">{who(i)}. {i.last_used_at ? `Last used ${agoInline(i.last_used_at)}` : "Never used"}.</p>
          </div>
          <div className="flex gap-1"><Button variant="ghost" size="icon" aria-label={`Change ${i.name}`} onClick={() => change(i)}><Pencil /></Button><Button variant="ghost" size="icon" aria-label={`Delete ${i.name}`} onClick={() => remove(i)}><Trash2 /></Button></div>
        </li>
      ))}
    </Rows>
  );
  const importButton = <Button size="sm" variant="outline" onClick={() => file.current?.click()}><FileUp />Import CSV</Button>;
  return (
    <Page title="Logins" need={NEED} width="narrow" description={ABOUT}>
      <input ref={file} type="file" accept=".csv,text/csv" hidden onChange={(e) => { void open(e.target.files?.[0]); e.target.value = ""; }} />
      <div className="space-y-10">
        <Section title="Website logins" action={of("login").length > 0 && <span className="flex flex-wrap justify-end gap-2">{importButton}<Button size="sm" onClick={() => setForm(blank("login"))}><Plus />Add login</Button></span>}>
          {of("login").length === 0 ? <EmptyState icon={LockKeyhole} title="Let your bots sign in by themselves" action={<><Button size="sm" onClick={() => setForm(blank("login"))}><Plus />Add login</Button>{importButton}</>}>Save a login, or import the ones you want from Chrome, Safari, Firefox, Bitwarden or another password manager. If a site asks for a code, the bot still asks you.</EmptyState>
            : <>{of("login").length > SEARCH_FROM && <Input aria-label="Search your logins" placeholder="Search" value={find} onChange={(e) => setFind(e.target.value)} className="mb-3" />}{list("login")}</>}
        </Section>
        <Section title="API keys" action={of("key").length > 0 && <Button size="sm" onClick={() => setForm(blank("key"))}><Plus />Add key</Button>}>
          {of("key").length === 0 ? <EmptyState icon={KeyRound} title="Connect a service that has an API" action={<Button size="sm" onClick={() => setForm(blank("key"))}><Plus />Add key</Button>}>For services that aren’t in Apps. A bot can read with your key, and always asks before it changes anything.</EmptyState> : list("key")}
        </Section>
      </div>
      {form && <EditDialog key={form.item?.id ?? form.kind} start={form} onClose={() => setForm(null)} />}
      {found && <ImportDialog found={found} onClose={() => setFound(null)} />}
      {confirm.dialog}
    </Page>
  );
}
