import { ArrowRight, Loader, Pencil, Plus, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { BotFieldset, RuleList } from "@/components/app/bot-form";
import { Field } from "@/components/app/field";
import { Page, Section } from "@/components/app/page";
import { WhenFields, whenProblem } from "@/components/app/routine-form";
import { BotAvatar } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { BOT_COLORS, RULES } from "@/data/constants";
import { buildBot, draftBot, openTemplate, useNeed, useStore, type BotFields } from "@/data/store";
import type { BotRule, BotSetup, Resource } from "@/data/types";
import { fetchTemplates, type BotTemplate } from "@/lib/api";
import { startText } from "@/lib/format";

const MAX_ROUTINES = 3;

type RoutineDraft = BotSetup["routines"][number] & { key: number };
type Draft = Pick<BotSetup, "limits" | "setup"> & { fields: BotFields; rules: BotRule[]; routines: RoutineDraft[]; from: "words" | "hand" | "template" };
const blankRoutine = (key: number): RoutineDraft => ({ key, name: "", instructions: "", schedule: { days: [0, 1, 2, 3, 4], time: "09:00", skip: [] }, trigger: null, holidays: "" });

const NEED: Resource[] = ["bots"];
const APPS: Resource[] = ["connections"]; // not waited for: without them the bot starts with no apps
export default function BotNew() {
  const count = useStore((s) => s.bots).length;
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [asked, setAsked] = useState<{ question: string; answer: string }[]>([]);
  const [refusal, setRefusal] = useState<{ cannot: string; instead: string } | null>(null);
  const [error, setError] = useState("");
  const [d, setD] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);
  const [templates, setTemplates] = useState<BotTemplate[]>([]);
  const [picked, setPicked] = useState<{ template: BotTemplate; answers: string[] } | null>(null);
  useEffect(() => { fetchTemplates().then(setTemplates, () => {}); }, []); // without them the page still works
  const color = BOT_COLORS[count % BOT_COLORS.length]![0];

  function write(words: string) {
    setText(words);
    setAsked([]); // they were about the old words
    setRefusal(null);
    setError("");
  }
  function review({ rules, routines, limits, setup, ...fields }: BotSetup, from: Draft["from"]) {
    setD({ fields: { ...fields, color }, rules, routines: routines.map((r, key) => ({ ...r, key })), limits, setup, from });
  }
  async function use(template: BotTemplate, answers: string[]) {
    if (busy) return;
    setBusy(true);
    const setup = await openTemplate(template.id, answers.map((a) => a.trim()));
    setBusy(false);
    if (setup) review(setup, "template");
  }
  async function describe(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (text.trim().length < 10) return setError("Say a little more, such as what to look for and how often.");
    setBusy(true);
    setRefusal(null);
    const got = await draftBot(text.trim(), asked.map((a) => ({ ...a, answer: a.answer.trim() })));
    setBusy(false);
    if (!got) return;
    if (got.bot) review(got.bot, "words");
    else if (got.questions.length) setAsked(got.questions.map((question) => ({ question, answer: "" })));
    else setRefusal(got);
  }
  useNeed(APPS);
  const apps = useStore((s) => s.connections);
  const byHand = () => setD({ fields: { name: "", job: text.trim().slice(0, 500), color, daily_limit_inr: 50, run_limit_inr: 10 }, rules: [...RULES, ...apps.flatMap((c) => (c.available && c.rules) || [])], routines: [], limits: [], setup: [], from: "hand" });

  return (
    <Page title="New bot" width="narrow" need={NEED} back={{ to: "/bots", label: "Bots" }} description={d ? { hand: "Give it one job. Nothing is created until you say so.", words: "A first draft from your words. Change anything that isn’t right.", template: "Ready-made for you to check. Change anything that isn’t right." }[d.from] : picked ? "A few words from you make it useful from the first day." : "Describe the job in your own words. You’ll check everything before it starts."} skeleton={<></>}>
      <AnimatePresence mode="wait" initial={false}>
        {!d && picked ? (
          <motion.form key="template" onSubmit={(e) => { e.preventDefault(); void use(picked.template, picked.answers); }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.18 }}>
            <h2 className="text-lg font-semibold">{picked.template.name}</h2>
            <p className="text-muted-foreground">{picked.template.about}</p>
            <div className="mt-6 space-y-5">
              {picked.template.questions.map((q, i) => <Field key={q.text} label={q.text}>{(p) => <Input {...p} autoFocus={i === 0} maxLength={150} disabled={busy} placeholder={q.example} value={picked.answers[i]} onChange={(e) => setPicked({ ...picked, answers: picked.answers.map((a, n) => (n === i ? e.target.value : a)) })} />}</Field>)}
              <p className="text-muted-foreground">Not sure? Leave it empty. You can fill it in on the next screen.</p>
            </div>
            <div className="mt-6 flex gap-2"><Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}Continue<ArrowRight /></Button><Button type="button" variant="ghost" disabled={busy} onClick={() => setPicked(null)}>Back</Button></div>
          </motion.form>
        ) : !d ? (
          <motion.form key="describe" onSubmit={(e) => void describe(e)} noValidate exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.18 }}>
            <Field label="What should this bot do?" error={error}>{(p) => <Textarea {...p} autoFocus rows={5} maxLength={2000} disabled={busy} className="min-h-36 p-4 text-base md:text-base" value={text} onChange={(e) => write(e.target.value)} placeholder="Say what to look for, how often, and what it must never do" />}</Field>
            {asked.length > 0 && (
              <div className="mt-6 space-y-5">
                {asked.map((a, i) => <Field key={a.question} label={a.question}>{(p) => <Input {...p} autoFocus={i === 0} maxLength={500} disabled={busy} value={a.answer} onChange={(e) => setAsked(asked.map((x, n) => (n === i ? { ...x, answer: e.target.value } : x)))} />}</Field>)}
                <p className="text-muted-foreground">Not sure? Leave one empty and it’s set up without it.</p>
              </div>
            )}
            {refusal && (
              <div role="status" className="mt-6 rounded-xl bg-muted p-5">
                <p className="font-medium">{refusal.cannot}</p>
                {refusal.instead && <><p className="mt-1 text-muted-foreground">It could do this: {refusal.instead}</p><Button type="button" variant="outline" size="sm" className="mt-4" onClick={() => write(refusal.instead)}>Use that instead</Button></>}
              </div>
            )}
            <div className="mt-5 flex min-h-10 flex-wrap items-center gap-2">
              <Button type="submit" disabled={busy}>{busy ? <><Loader className="animate-spin" />Setting it up</> : <>{asked.length ? "Continue" : "Set it up"}<ArrowRight /></>}</Button>
              <Button type="button" variant="ghost" disabled={busy} onClick={byHand}>Set up by hand</Button>
              <p className="ml-auto text-xs text-muted-foreground">Uses one message from your plan</p>
            </div>
            {!text && templates.length > 0 && (
              <Section title="Or start from a ready-made bot" note="Opening one doesn’t use a message." className="mt-12">
                <ul className="grid gap-3 sm:grid-cols-2">{templates.map((t) => <li key={t.id}><button type="button" disabled={busy} onClick={() => (t.questions.length ? setPicked({ template: t, answers: t.questions.map(() => "") }) : void use(t, []))} className="h-full w-full rounded-lg border p-4 text-left hover:border-input/60 hover:bg-muted"><span className="block font-medium">{t.name}</span><span className="mt-1 block text-muted-foreground">{t.about}</span></button></li>)}</ul>
              </Section>
            )}
          </motion.form>
        ) : (
          <motion.div key="review" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.24 }}>
            <Review d={d} setD={setD} back={() => { setD(null); setPicked(null); }} done={(id) => navigate(`/bots/${id}`)} />
          </motion.div>
        )}
      </AnimatePresence>
    </Page>
  );
}

function Review({ d, setD, back, done }: { d: Draft; setD: (d: Draft) => void; back: () => void; done: (id: string) => void }) {
  const navigate = useNavigate();
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const timed = d.routines.filter((r) => r.schedule || r.trigger);
  const change = (key: number, patch: Partial<RoutineDraft>) => setD({ ...d, routines: d.routines.map((r) => (r.key === key ? { ...r, ...patch } : r)) });
  const problems = (r: RoutineDraft) => ({ name: r.name.trim() ? "" : "Give it a name.", instructions: r.instructions.trim() ? "" : "Say what it should do.", when: whenProblem(r) });
  const noName = d.fields.name.trim() ? "" : "Give the bot a name.";

  async function create(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setTried(true);
    if (noName || d.routines.some((r) => Object.values(problems(r)).some(Boolean))) return void toast.error("Something is missing", { description: "Check the fields marked in red." });
    setBusy(true);
    const bot = await buildBot({
      ...d.fields, name: d.fields.name.trim(), job: d.fields.job.trim(), rules: Object.fromEntries(d.rules.map((r) => [r.id, r.choice])),
      routines: d.routines.map((r) => ({ name: r.name.trim(), instructions: r.instructions.trim(), schedule: r.schedule, trigger: r.trigger })),
    });
    setBusy(false);
    if (!bot) return;
    toast.success(`${bot.name} is ready`, timed.length ? { description: "Try its routine here, then turn it on." } : { description: "Give it a task or chat with it." });
    done(bot.id);
  }

  return (
    <form noValidate onSubmit={(e) => void create(e)} className="space-y-10">
      <div className="flex items-center gap-4 rounded-xl bg-muted p-5"><BotAvatar bot={{ ...d.fields, paused: false }} size="lg" /><div className="min-w-0"><p className="truncate text-lg font-semibold">{d.fields.name || "Unnamed bot"}</p><p className="text-muted-foreground">{timed.length && timed.every((r) => !whenProblem(r)) ? timed.map(startText).join(". ") : "Works when you ask it to"}</p></div><Button type="button" variant="ghost" size="sm" className="ml-auto" disabled={busy} onClick={back}><Pencil />Start over</Button></div>
      {d.setup.length > 0 && (
        <div className="rounded-xl bg-attention-soft p-5"><h2 className="text-base font-semibold">Before it can work</h2><ul className="mt-2 list-disc space-y-1 pl-5">{d.setup.map((s) => <li key={s}>{s}{s.includes(" in Apps") && <> <Link to="/apps" target="_blank" className="font-medium text-link hover:underline">Open Apps</Link></>}</li>)}</ul></div>
      )}
      {d.limits.length > 0 && <Section title="What it can’t do"><ul className="list-disc space-y-1 pl-5">{d.limits.map((s) => <li key={s}>{s}</li>)}</ul></Section>}
      <BotFieldset value={d.fields} onChange={(fields) => setD({ ...d, fields })} error={tried ? noName : ""} />
      <Section title="What it does by itself" note="Saved as routines, which start off. Turn them on when you like the result.">
        <div className="space-y-4">
          {d.routines.map((r, i) => {
            const errors = tried ? problems(r) : { name: "", instructions: "", when: "" };
            return (
              <div key={r.key} role="group" aria-label={r.name || `Routine ${i + 1}`} className="rounded-lg border">
                <div className="space-y-5 p-4 sm:p-5">
                  <Field label="Name" error={errors.name}>{(p) => <Input {...p} maxLength={80} value={r.name} onChange={(e) => change(r.key, { name: e.target.value })} />}</Field>
                  <Field label="What to do each time" error={errors.instructions}>{(p) => <Textarea {...p} rows={4} className="min-h-28" maxLength={4000} value={r.instructions} onChange={(e) => change(r.key, { instructions: e.target.value })} />}</Field>
                </div>
                <div className="space-y-5 border-t p-4 sm:p-5"><WhenFields value={r} onChange={(w) => change(r.key, w)} error={errors.when} holidays={r.holidays} /></div>
                <div className="border-t p-2"><Button type="button" variant="ghost" size="sm" onClick={() => setD({ ...d, routines: d.routines.filter((x) => x.key !== r.key) })}><X />Remove this routine</Button></div>
              </div>
            );
          })}
          {d.routines.length < MAX_ROUTINES && <Button type="button" variant="outline" onClick={() => setD({ ...d, routines: [...d.routines, blankRoutine(Math.max(-1, ...d.routines.map((r) => r.key)) + 1)] })}><Plus />{d.routines.length ? "Add another" : "Add a routine"}</Button>}
        </div>
      </Section>
      <Section title="What it may do" note={d.from === "hand" ? "Connected apps start off. Turn on the ones its job needs." : "Email, calendar, browser and connected apps start off unless the job needs them."}><RuleList name="new" rules={d.rules} onChange={(id, choice) => setD({ ...d, rules: d.rules.map((r) => (r.id === id ? { ...r, choice } : r)) })} /></Section>
      <div className="flex justify-end gap-2 border-t pt-5"><Button type="button" variant="outline" onClick={() => navigate("/bots")}>Cancel</Button><Button type="submit" disabled={busy}>{busy && <Loader className="animate-spin" />}Create bot</Button></div>
    </form>
  );
}
