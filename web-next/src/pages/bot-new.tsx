import { ArrowRight, Loader, Pencil } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { BotFieldset, RuleList } from "@/components/app/bot-form";
import { Field, SwitchRow } from "@/components/app/field";
import { Page, Section } from "@/components/app/page";
import { DayPicker } from "@/components/app/routine-form";
import { BotAvatar } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { BOT_COLORS, RULES } from "@/data/constants";
import { createBot, saveRoutine, useStore, type BotFields } from "@/data/store";
import type { Resource, RuleChoice } from "@/data/types";
import { scheduleText } from "@/lib/format";

const IDEAS = [
  ["Watch prices", "Check the price of the Nimbus 13 laptop every morning and tell me when it drops below ₹65,000."],
  ["Market brief", "Every weekday at 9:30, sum up what moved the Indian markets, with a source for each point."],
  ["Bill tracker", "Track my bills from my email and tell me every Monday what’s due. Always ask before emailing anyone."],
] as const;

type Draft = { fields: BotFields; schedule: { days: number[]; time: string }; repeats: boolean; rules: Record<string, RuleChoice> };
/** Turns a description into a first draft of the bot. Rough on purpose: you check and change everything before it is made. */
function draftFrom(text: string, count: number): Draft {
  const t = text.toLowerCase();
  const name = /price/.test(t) ? "Price Bot" : /market|stock/.test(t) ? "Market Bot" : /bill/.test(t) ? "Bills Bot" : /news/.test(t) ? "News Bot" : /e-?mail|inbox/.test(t) ? "Mail Bot" : /job/.test(t) ? "Jobs Bot" : "New Bot";
  const time = /(\d{1,2})[:.](\d{2})/.exec(t);
  const one = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"].findIndex((d) => t.includes(d));
  const days = one >= 0 ? [one] : /weekday/.test(t) ? [0, 1, 2, 3, 4] : [0, 1, 2, 3, 4, 5, 6];
  const mail = /e-?mail|inbox|bill/.test(t);
  return {
    fields: { name, job: text.trim(), color: BOT_COLORS[count % BOT_COLORS.length]![0], daily_limit_inr: 25, run_limit_inr: 5 },
    schedule: { days, time: time ? `${time[1]!.padStart(2, "0")}:${time[2]}` : "09:00" },
    repeats: /every|daily|weekday|morning|each/.test(t),
    rules: { read_email: mail ? "allow" : "never", read_calendar: /calendar|meeting/.test(t) ? "allow" : "never" },
  };
}

const NEED: Resource[] = ["bots"];
export default function BotNew() {
  const count = useStore((s) => s.bots).length;
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [stage, setStage] = useState<"describe" | "review">("describe");
  const [d, setD] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);

  function describe(e: FormEvent) {
    e.preventDefault();
    if (text.trim().length < 10) return setError("Say a little more, such as what to look for and how often.");
    setD(draftFrom(text, count));
    setStage("review");
  }
  async function create() {
    if (!d || busy) return;
    if (!d.fields.name.trim()) return setError("Give the bot a name.");
    if (d.repeats && !d.schedule.days.length) return void toast.error("Pick at least one day", { description: "Or turn off “Run by itself”." });
    setBusy(true);
    const bot = await createBot({ ...d.fields, name: d.fields.name.trim() }, d.rules);
    const repeats = bot && d.repeats && (await saveRoutine({ name: `${bot.name}’s routine`, instructions: d.fields.job.trim() || text.trim(), steps: [], bot_id: bot.id, schedule: { ...d.schedule, skip: [] } }));
    setBusy(false);
    if (!bot) return;
    toast.success(`${bot.name} is ready`, { description: repeats ? `Runs by itself: ${scheduleText(d.schedule)}.` : "Give it a task or chat with it." });
    navigate(`/bots/${bot.id}`);
  }

  return (
    <Page title="New bot" width="narrow" need={NEED} back={{ to: "/bots", label: "Bots" }} description={stage === "review" ? "A first draft from your words. Change anything that isn’t right." : "Describe the job in your own words. You’ll check everything before it starts."} skeleton={<></>}>
      <AnimatePresence mode="wait" initial={false}>
        {stage !== "review" ? (
          <motion.form key="describe" onSubmit={describe} noValidate exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.18 }}>
            <Field label="What should this bot do?" error={error}>{(p) => <Textarea {...p} autoFocus rows={5} maxLength={500} className="min-h-36 p-4 text-base md:text-base" value={text} onChange={(e) => { setText(e.target.value); setError(""); }} placeholder="Say what to look for, how often, and what it must never do" />}</Field>
            <div className="mt-5 flex min-h-10 items-center gap-4">
              <Button type="submit">Set it up<ArrowRight /></Button>
            </div>
            <Section title="Or start from one of these" className="mt-12">
              <ul className="grid gap-3 sm:grid-cols-3">{IDEAS.map(([title, body]) => <li key={title}><button type="button" onClick={() => { setText(body); setError(""); }} className="h-full w-full rounded-lg border p-4 text-left hover:border-input/60 hover:bg-muted"><span className="block font-medium">{title}</span><span className="mt-1 block text-muted-foreground">{body}</span></button></li>)}</ul>
            </Section>
          </motion.form>
        ) : d && (
          <motion.div key="review" className="space-y-10" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.24 }}>
            <div className="flex items-center gap-4 rounded-xl bg-muted p-5"><BotAvatar bot={{ ...d.fields, paused: false }} size="lg" /><div className="min-w-0"><p className="truncate text-lg font-semibold">{d.fields.name || "Unnamed bot"}</p><p className="text-muted-foreground">{d.repeats && d.schedule.days.length ? scheduleText(d.schedule) : "Works when you ask it to"}</p></div><Button variant="ghost" size="sm" className="ml-auto" onClick={() => setStage("describe")}><Pencil />Start over</Button></div>
            <BotFieldset value={d.fields} onChange={(fields) => { setD({ ...d, fields }); setError(""); }} error={error} />
            <Section title="When it runs">
              <div className="rounded-lg border">
                <SwitchRow label="Run by itself" hint="Saved as a routine you can change or pause." checked={d.repeats} onChange={(repeats) => setD({ ...d, repeats })} />
                {d.repeats && <div className="grid gap-5 border-t p-4 sm:grid-cols-[1fr_auto]"><DayPicker days={d.schedule.days} onChange={(days) => setD({ ...d, schedule: { ...d.schedule, days } })} /><Field label="Time" className="content-start">{(p) => <Input {...p} type="time" className="w-36" value={d.schedule.time} onChange={(e) => e.target.value && setD({ ...d, schedule: { ...d.schedule, time: e.target.value } })} />}</Field></div>}
              </div>
            </Section>
            <Section title="What it may do" note="Email and calendar start off unless the job mentions them."><RuleList name="new" rules={RULES.map((r) => ({ ...r, choice: d.rules[r.id] ?? r.choice }))} onChange={(id, c) => setD({ ...d, rules: { ...d.rules, [id]: c } })} /></Section>
            <div className="flex justify-end gap-2 border-t pt-5"><Button variant="outline" onClick={() => navigate("/bots")}>Cancel</Button><Button disabled={busy} onClick={() => void create()}>{busy && <Loader className="animate-spin" />}Create bot</Button></div>
          </motion.div>
        )}
      </AnimatePresence>
    </Page>
  );
}
