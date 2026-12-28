import { ChevronDown, Download, Loader } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, NavLink, useParams } from "react-router-dom";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { Field, Pick, SettingRow, SwitchRow, TimeInput } from "@/components/app/field";
import { Page, Rows, Section } from "@/components/app/page";
import { PlanPicker } from "@/components/app/plan-picker";
import { TimeZoneSelect } from "@/components/app/time-zone";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { cancelPlan, deleteModelKey, exportAll, listModels, refresh, saveModelKey, sayFailed, setBilling, switchModel, updateSettings, useStore } from "@/data/store";
import type { Plan, PlanId, Provider, Resource } from "@/data/types";
import type { PaidPlan } from "@/lib/api";
import { signOut } from "@/lib/auth";
import { download } from "@/lib/download";
import { clockOf, inr, shortDate } from "@/lib/format";
import { pay } from "@/lib/razorpay";
import { useTheme, type Theme } from "@/lib/theme";
import { cn } from "@/lib/utils";

const SECTIONS = { general: ["General", General], messages: ["Brief and messages", Messages], model: ["AI model", Model], plan: ["Plan", PlanSection], privacy: ["Privacy", Privacy] } as const;
type Id = keyof typeof SECTIONS;
const NEED: Record<Id, Resource[]> = { general: ["settings"], messages: ["settings", "connections"], model: ["models"], plan: ["billing"], privacy: ["settings"] };

export default function Settings() {
  const { section = "general" } = useParams();
  if (!(section in SECTIONS)) return <Navigate to="/settings" replace />;
  const Body = SECTIONS[section as Id][1];
  return (
    <Page title="Settings" need={NEED[section as Id]}>
      <div className="grid gap-x-12 gap-y-7 lg:grid-cols-[11rem_minmax(0,1fr)]">
        <SectionNav section={section} />
        <div className="max-w-3xl min-w-0 space-y-10"><Body key={section} /></div>
      </div>
    </Page>
  );
}
/** On a phone the list scrolls sideways, so bring the open section into view. */
function SectionNav({ section }: { section: string }) {
  const nav = useRef<HTMLElement>(null);
  useEffect(() => void nav.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" }), [section]);
  return (
    <nav ref={nav} aria-label="Settings" className="-mx-4 overflow-x-auto px-4 [scrollbar-width:none] sm:-mx-8 sm:px-8 lg:mx-0 lg:px-0">
      <ul className="flex w-max gap-1 pr-4 lg:w-auto lg:flex-col lg:pr-0">
        {(Object.keys(SECTIONS) as Id[]).map((id) => <li key={id}><NavLink end to={id === "general" ? "/settings" : `/settings/${id}`} className={({ isActive }) => cn("flex h-9 items-center rounded-md px-3 font-medium whitespace-nowrap text-muted-foreground -outline-offset-2 hover:bg-accent hover:text-foreground", isActive && "bg-secondary text-foreground")}>{SECTIONS[id][0]}</NavLink></li>)}
      </ul>
    </nav>
  );
}
const Card = ({ className, ...p }: React.ComponentProps<"div">) => <div className={cn("divide-y rounded-lg border bg-card", className)} {...p} />;
type Patch = Parameters<typeof updateSettings>[0];
/** Saves and says so. The control already shows the new value, and goes back if the server says no. */
const save = (patch: Patch) => void updateSettings(patch).then((ok) => ok && toast.success("Saved", { id: "saved" }));

function General() {
  const s = useStore((x) => x.settings);
  const { theme, setTheme } = useTheme();
  const [name, setName] = useState(s.name);
  return (
    <>
      <Section title="You">
        <Card>
          <form onSubmit={(e) => { e.preventDefault(); save({ name: name.trim() }); }}>
            <SettingRow label="Name" hint="How this app greets you.">{(id) => <span className="flex w-full gap-2 sm:w-72"><Input id={id} value={name} maxLength={60} autoComplete="name" onChange={(e) => setName(e.target.value)} />{name.trim() !== s.name && <Button type="submit">Save</Button>}</span>}</SettingRow>
          </form>
          {s.email && <div className="flex flex-wrap justify-between gap-2 p-4"><span className="font-medium">Email</span><span className="text-muted-foreground">{s.email}</span></div>}
          <SettingRow label="Time zone" hint="Reminders and routines follow this clock.">{(id) => <TimeZoneSelect id={id} value={s.timezone} onChange={(timezone) => save({ timezone })} />}</SettingRow>
        </Card>
      </Section>
      <Section title="This app">
        <Card>
          <SettingRow label="Theme">{(id) => <Pick id={id} className="w-48" value={theme} onChange={(t) => setTheme(t as Theme)} options={[["light", "Light"], ["dark", "Dark"], ["system", "Same as this device"]]} />}</SettingRow>
          <SwitchRow label="Single-key shortcuts" hint="Press N for a new task, or G then T for Tasks. Search stays on either way." checked={s.shortcuts} onChange={(shortcuts) => void updateSettings({ shortcuts })} />
        </Card>
      </Section>
    </>
  );
}

function Messages() {
  const s = useStore((x) => x.settings);
  const telegram = useStore((x) => x.connections).some((c) => c.id === "telegram" && c.connected);
  const google = useStore((x) => x.connections);
  const on = (id: string) => google.some((c) => c.id === id && c.connected);
  const part = (k: keyof typeof s.brief_sections) => (v: boolean) => save({ brief_sections: { ...s.brief_sections, [k]: v } });
  return (
    <>
      <Section title="Morning brief" note="One short message with what matters today.">
        <Card>
          <SwitchRow label="Send a morning brief" checked={s.brief_enabled} onChange={(brief_enabled) => save({ brief_enabled })} />
          {s.brief_enabled && (
            <>
              <SettingRow label="Time">{(id) => <TimeInput id={id} value={s.brief_time} onSave={(brief_time) => save({ brief_time })} />}</SettingRow>
              <SwitchRow label="Reminders" checked={s.brief_sections.reminders} onChange={part("reminders")} />
              <SwitchRow label="Calendar" checked={s.brief_sections.calendar && on("calendar")} disabled={!on("calendar")} onChange={part("calendar")} hint={!on("calendar") && <>Connect Google Calendar in <Link to="/apps" className="font-medium text-link hover:underline">Apps</Link> first.</>} />
              <SwitchRow label="Email" checked={s.brief_sections.email && on("gmail")} disabled={!on("gmail")} onChange={part("email")} hint={!on("gmail") && <>Connect Gmail in <Link to="/apps" className="font-medium text-link hover:underline">Apps</Link> first.</>} />
            </>
          )}
        </Card>
      </Section>
      <Section title="Check-ins" note="Jarvis does nothing until you say yes.">
        <Card>
          <SwitchRow label="Offer help with what it notices" hint="Once a day it looks at your new email, events and failed tasks, and offers help when it’s worth it. It also suggests routines for what you ask often." checked={s.check_ins} onChange={(check_ins) => save({ check_ins })} />
        </Card>
      </Section>
      <Section title="How Jarvis reaches you">
        <Card>
          <SettingRow label="Send messages to" hint={!telegram && <><Link to="/apps" className="font-medium text-link hover:underline">Connect Telegram</Link> to get them on your phone.</>}>{(id) => <Pick id={id} className="w-48" value={s.preferred_channel} onChange={(v) => { if (v === "telegram" && !telegram) return void toast.error("Telegram isn’t connected yet", { description: "Connect it in Apps, then choose it here." }); save({ preferred_channel: v as "web" | "telegram" }); }} options={[["web", "This app"], ["telegram", "Telegram"]]} />}</SettingRow>
          <SwitchRow label="Quiet hours" hint={s.quiet_enabled ? `Messages are held from ${clockOf(s.quiet_start)} to ${clockOf(s.quiet_end)}, then sent.` : "Messages can arrive at any time."} checked={s.quiet_enabled} onChange={(quiet_enabled) => save({ quiet_enabled })} />
          {s.quiet_enabled && <div className="flex flex-wrap gap-5 p-4"><Field label="From">{(p) => <TimeInput {...p} value={s.quiet_start} onSave={(quiet_start) => save({ quiet_start })} />}</Field><Field label="To">{(p) => <TimeInput {...p} value={s.quiet_end} onSave={(quiet_end) => save({ quiet_end })} />}</Field></div>}
        </Card>
      </Section>
    </>
  );
}

const PROVIDERS: Record<Provider, { name: string; keys: string }> = {
  anthropic: { name: "Anthropic", keys: "https://platform.claude.com/settings/keys" },
  openai: { name: "OpenAI", keys: "https://platform.openai.com/api-keys" },
  gemini: { name: "Google Gemini", keys: "https://aistudio.google.com/apikey" },
  openrouter: { name: "OpenRouter", keys: "https://openrouter.ai/settings/keys" },
};
type KeyForm = { provider: Provider; key: string; model: string; models: string[]; checked: boolean; error: string; busy: boolean };
function Model() {
  const { configured, default: own, keys } = useStore((s) => s.models);
  const active = keys.find((k) => k.active)?.provider ?? null;
  const confirm = useConfirm();
  const [form, setForm] = useState<KeyForm | null>(null);
  const saved = form && keys.find((k) => k.provider === form.provider);
  const edit = (patch: Partial<KeyForm>) => setForm((f) => f && { ...f, ...patch });
  const start = (provider: Provider) => {
    const k = keys.find((x) => x.provider === provider);
    setForm({ provider, key: "", model: k?.model ?? "", models: k ? [k.model] : [], checked: false, error: "", busy: false });
    if (k) void check(provider, "", k.model);
  };
  /** Asks the provider which models this key can use, which also shows that the key works. */
  async function check(provider: Provider, key: string, wanted: string) {
    edit({ busy: true, error: "" });
    try {
      const models = await listModels(provider, key);
      setForm((f) => (f?.provider !== provider ? f : models.length ? { ...f, busy: false, checked: true, models, model: models.includes(wanted) ? wanted : models[0]! } : { ...f, busy: false, error: "This key can’t use any chat models." }));
    } catch (e) {
      setForm((f) => (f?.provider !== provider ? f : { ...f, busy: false, error: e instanceof Error ? e.message : "The key couldn’t be checked." }));
    }
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!form || form.busy) return;
    if (!form.checked) {
      if (!saved && form.key.trim().length < 8) return edit({ error: "That doesn’t look like a full key. Copy it again from your provider." });
      return check(form.provider, form.key, form.model);
    }
    edit({ busy: true, error: "" });
    try {
      await saveModelKey(form.provider, form.model, form.key);
      toast.success(`Jarvis now runs on ${PROVIDERS[form.provider].name}`);
      setForm(null);
    } catch (err) {
      edit({ busy: false, error: err instanceof Error ? err.message : "The key wasn’t saved." });
    }
  }
  const row = (id: Provider | null, name: string, sub: string, extra?: React.ReactNode) => (
    <li key={id ?? "default"} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4">
      <label className="flex min-w-0 flex-1 basis-56 items-center gap-3.5"><input type="radio" name="model" className="size-4.5 accent-primary" checked={active === id} onChange={() => void switchModel(id).then((ok) => ok && toast.success(id ? `Jarvis now runs on ${name}` : "Jarvis is back on its own model"))} /><span className="min-w-0"><span className="block font-medium">{name}</span><span className="block truncate text-muted-foreground">{sub}</span></span></label>{extra}
    </li>
  );
  return (
    <>
      <Section title="What Jarvis runs on">
        <Rows>
          {row(null, "Jarvis’s own model", own.model ? `${own.model}, included in your plan` : "Included in your plan")}
          {keys.map((k) => row(k.provider, PROVIDERS[k.provider]?.name ?? k.provider, `${k.model}, key ending in ${k.hint}`, <span className="flex gap-1"><Button size="sm" variant="ghost" onClick={() => start(k.provider)}>Edit</Button><Button size="sm" variant="ghost" onClick={() => confirm.ask({ title: `Remove your ${PROVIDERS[k.provider].name} key?`, body: active === k.provider ? "Jarvis goes back to its own model." : "You can add it again later.", yes: "Remove key", onYes: () => void deleteModelKey(k.provider).then((ok) => ok && toast.success("Key removed")) })}>Remove</Button></span>))}
        </Rows>
      </Section>
      {!configured && <p className="text-muted-foreground">This server isn’t set up to keep your own keys, so Jarvis runs on its own model.</p>}
      {configured && (Object.keys(PROVIDERS) as Provider[]).some((p) => !keys.some((k) => k.provider === p)) && (
        <Section title="Use your own key" note="Choose the model yourself. The provider bills you directly.">
          <Rows>{(Object.keys(PROVIDERS) as Provider[]).filter((p) => !keys.some((k) => k.provider === p)).map((p) => <li key={p} className="flex items-center justify-between gap-4 p-4"><span className="font-medium">{PROVIDERS[p].name}</span><Button size="sm" variant="outline" aria-label={`Add key for ${PROVIDERS[p].name}`} onClick={() => start(p)}>Add key</Button></li>)}</Rows>
        </Section>
      )}
      <Dialog open={form !== null} onOpenChange={(o) => !o && setForm(null)}>
        <DialogContent>
          {form && (
            <form className="grid gap-5" noValidate onSubmit={(e) => void submit(e)}>
              <DialogHeader><DialogTitle>{PROVIDERS[form.provider].name}</DialogTitle><DialogDescription>Your key is kept encrypted and never shown again. <a href={PROVIDERS[form.provider].keys} target="_blank" rel="noopener noreferrer" className="font-medium text-link hover:underline">Get a key</a></DialogDescription></DialogHeader>
              <Field label="API key" error={form.error} hint={saved ? `Leave empty to keep the key ending in ${saved.hint}.` : undefined}>{(p) => <Input {...p} type="password" autoComplete="off" maxLength={400} value={form.key} onChange={(e) => edit({ key: e.target.value, error: "", checked: false })} />}</Field>
              {form.checked && <Field label="Model">{(p) => <ModelSelect {...p} value={form.model} models={form.models} onChange={(model) => edit({ model })} />}</Field>}
              <DialogFooter><Button type="button" variant="outline" onClick={() => setForm(null)}>Cancel</Button><Button type="submit" disabled={form.busy}>{form.busy && <Loader className="animate-spin" />}{form.checked ? "Save and use" : form.busy ? "Checking" : "Check key"}</Button></DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
      {confirm.dialog}
    </>
  );
}

/** A native list, because a provider can offer hundreds of models. */
function ModelSelect({ value, models, onChange, ...p }: { value: string; models: string[]; onChange: (m: string) => void; id: string; "aria-describedby"?: string; "aria-invalid"?: boolean }) {
  return <span className="relative block"><select {...p} value={value} onChange={(e) => onChange(e.target.value)} className="h-10 w-full appearance-none truncate rounded-md border border-input bg-card pr-9 pl-3 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50">{models.map((m) => <option key={m}>{m}</option>)}</select><ChevronDown aria-hidden="true" className="pointer-events-none absolute top-3 right-3 size-4 text-muted-foreground" /></span>;
}

function PlanSection() {
  const b = useStore((s) => s.billing);
  const confirm = useConfirm();
  const [buying, setBuying] = useState<Plan | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [waitingFor, setWaitingFor] = useState<PlanId | null>(null);
  const plan = b?.plans.find((p) => p.id === b.plan);

  // Paid, but the bank hasn't settled the first charge yet: keep checking for two minutes.
  const settled = waitingFor !== null && b?.plan === waitingFor;
  useEffect(() => {
    if (!waitingFor) return;
    if (settled) { setWaitingFor(null); return void toast.success("Your payment is confirmed"); }
    let tries = 0;
    const t = setInterval(() => { if (++tries > 24) setWaitingFor(null); else void refresh("billing"); }, 5000);
    return () => clearInterval(t);
  }, [waitingFor, settled]);

  if (!b || !plan) return null;
  const paid = plan.id !== "free";
  const ends = b.cancelled ? b.renews_at : null;
  const cancel = () => confirm.ask({
    title: `Cancel ${plan.name}?`, body: `${b.payment_failed || !b.renews_at ? "It stops now and you move to Free." : `You keep it until ${shortDate(b.renews_at)}, then move to Free.`} Your bots, chats and memories stay.`, yes: "Cancel plan", no: `Keep ${plan.name}`,
    onYes: () => void cancelPlan().then((ok) => ok && toast.success("Your plan won’t renew")),
  });
  const buy = async () => {
    const id = buying!.id as PaidPlan;
    setBusy(true);
    try {
      const result = await pay(id);
      if (result === "closed") return;
      setOpen(false);
      if (result === "paid" || result.plan !== id) { setWaitingFor(id); return void refresh("billing"); }
      setBilling(result);
      toast.success(`You’re on ${buying!.name}`);
    } catch (e) {
      sayFailed("The payment didn’t start", e);
    } finally {
      setBusy(false);
    }
  };
  const button = (p: Plan) => {
    if (p.id === plan.id) return paid && !b.cancelled ? <Button variant="outline" onClick={cancel}>Cancel plan</Button> : <Button variant="outline" disabled>{ends ? "Ending soon" : "Current plan"}</Button>;
    if (p.id === "free") return <Button variant="outline" disabled={b.cancelled} onClick={cancel}>{b.cancelled ? "Starts next" : "Move to Free"}</Button>;
    return <Button variant={paid ? "outline" : "default"} disabled={!b.payments || waitingFor !== null} onClick={() => { setBuying(p); setOpen(true); }}>Choose {p.name}</Button>;
  };
  return (
    <>
      {waitingFor && <p role="status" className="flex items-center gap-2.5 rounded-lg bg-selected p-4 text-selected-foreground"><Loader className="size-4 shrink-0 animate-spin" aria-hidden="true" />Your payment is being confirmed. This can take a minute or two.</p>}
      {b.payment_failed && <p role="alert" className="rounded-lg bg-destructive-soft p-4">Your last payment didn’t go through. Razorpay will try again, so check your card or UPI app.</p>}
      {b.own_key_needed && <p role="status" className="rounded-lg bg-selected p-4 text-selected-foreground">Turn on your own AI key to get these limits. Until then you have the Free ones. <Link to="/settings/model" className="font-medium underline underline-offset-3">Go to AI model</Link></p>}
      <Section title="Your plan" note={ends ? `${plan.name} ends on ${shortDate(ends)}. After that you’re on Free.` : paid ? `${plan.name} costs ${inr(plan.price_inr)} a month${b.renews_at ? ` and renews on ${shortDate(b.renews_at)}` : ""}.` : "You’re on Free. Limits restart every night."}>
        <PlanPicker plans={b.plans} current={plan.id} action={button} />
        {!b.payments && <p className="mt-4 text-muted-foreground">Payments aren’t set up on this server yet, so paid plans can’t be bought.</p>}
      </Section>
      <Dialog open={open && !busy} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader><DialogTitle>Change to {buying?.name}</DialogTitle><DialogDescription>{paid ? `Your ${plan.name} plan ends as soon as ${buying?.name} starts. Days you haven’t used aren’t refunded.` : "You pay with Razorpay, by UPI or card."}</DialogDescription></DialogHeader>
          <div className="flex items-baseline justify-between rounded-lg bg-muted p-4"><span className="text-base font-medium">{buying?.name}, monthly</span><span className="tnum text-xl font-semibold">{inr(buying?.price_inr ?? 0)}</span></div>
          <p className="text-muted-foreground">It renews every month until you cancel.</p>
          <DialogFooter><Button variant="outline" onClick={() => setOpen(false)}>Not now</Button><Button onClick={() => void buy()}>Continue to payment</Button></DialogFooter>
        </DialogContent>
      </Dialog>
      {busy && <p role="status" className="flex items-center gap-2.5 text-muted-foreground"><Loader className="size-4 animate-spin" aria-hidden="true" />Waiting for Razorpay</p>}
      {confirm.dialog}
    </>
  );
}

function Privacy() {
  const [busy, setBusy] = useState(false);
  return (
    <>
      <Section title="Your data">
        <Card>
          <SettingRow label="What Jarvis remembers" hint="Read, change or remove anything.">{(id) => <Button id={id} asChild variant="outline"><Link to="/memory">Open Memory</Link></Button>}</SettingRow>
          <SettingRow label="Download everything" hint="Bots, chats, tasks, routines, reminders and memories, as one JSON file.">{(id) => <Button id={id} variant="outline" disabled={busy} onClick={() => { setBusy(true); void exportAll().then((all) => { setBusy(false); if (all) { download("jarvis-data.json", JSON.stringify(all, null, 2), "application/json"); toast.success("Your data is downloaded"); } }); }}>{busy ? <Loader className="animate-spin" /> : <Download />}{busy ? "Collecting" : "Download"}</Button>}</SettingRow>
        </Card>
      </Section>
      <Section title="Account">
        <Card>
          <SettingRow label="Sign out" hint="Routines keep running while you’re away.">{(id) => <Button id={id} variant="outline" onClick={signOut}>Sign out</Button>}</SettingRow>
        </Card>
      </Section>
    </>
  );
}
