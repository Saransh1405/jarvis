import { Lock } from "lucide-react";
import type { RuleChoice, BotRule, Bot } from "@/data/types";
import { BOT_COLORS } from "@/data/constants";
import { botColor } from "@/components/app/status";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { BotFields } from "@/data/store";
import { inr } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Field, Pick } from "./field";

const DAILY = [10, 25, 50, 100, 250, 500];
const RUN = [2, 5, 10, 25, 50, 100];
/** A limit set somewhere else still shows in the list. */
const withSaved = (list: number[], saved: number | null) => (saved === null || list.includes(saved) ? list : [...list, saved].sort((a, b) => a - b));

/** Name, job, colour and limits. Used to create a bot and to change one. */
export function BotFieldset({ value: f, onChange, error, jobHint }: { value: BotFields; onChange: (f: BotFields) => void; error?: string; jobHint?: string }) {
  return (
    <div className="grid gap-6">
      <Field label="Name" error={error}>{(p) => <Input {...p} maxLength={40} value={f.name} onChange={(e) => onChange({ ...f, name: e.target.value })} />}</Field>
      <Field label="Its job" hint={jobHint}>{(p) => <Textarea {...p} rows={3} maxLength={500} value={f.job} onChange={(e) => onChange({ ...f, job: e.target.value })} />}</Field>
      <fieldset>
        <legend className="mb-2 font-medium">Colour</legend>
        <div className="flex flex-wrap gap-2.5">
          {BOT_COLORS.map(([c, name]) => (
            <label key={c} title={name} className="relative size-10 rounded-lg ring-offset-2 ring-offset-background has-checked:ring-2 has-checked:ring-foreground has-focus-visible:outline-2 has-focus-visible:outline-offset-4 has-focus-visible:outline-ring bg-(--bot) dark:bg-(--bot-dark)" style={botColor(c)}>
              <input type="radio" name="bot-colour" className="absolute inset-0 size-full cursor-pointer opacity-0" checked={f.color === c} onChange={() => onChange({ ...f, color: c })} /><span className="sr-only">{name}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="grid gap-6 sm:grid-cols-2">
        <Field label="Most it may spend in a day" hint="It stops here until midnight.">{(p) => <Pick {...p} className="w-full" value={String(f.daily_limit_inr ?? "none")} onChange={(v) => onChange({ ...f, daily_limit_inr: v === "none" ? null : Number(v) })} options={[...withSaved(DAILY, f.daily_limit_inr).map((n) => [String(n), inr(n)] as const), ["none", "No limit"]]} />}</Field>
        <Field label="Most one task may cost" hint="It stops and gives you what it has.">{(p) => <Pick {...p} className="w-full" value={String(f.run_limit_inr)} onChange={(v) => onChange({ ...f, run_limit_inr: Number(v) })} options={withSaved(RUN, f.run_limit_inr).map((n) => [String(n), inr(n)] as const)} />}</Field>
      </div>
    </div>
  );
}

const CHOICES: [RuleChoice, string][] = [["allow", "By itself"], ["ask", "Ask me"], ["never", "Never"]];
export function RuleList({ rules, onChange, name }: { rules: BotRule[]; onChange: (id: string, c: RuleChoice) => void; name: string }) {
  return (
    <ul className="divide-y rounded-lg border bg-card">
      {rules.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-x-6 gap-y-2.5 px-4 py-3 sm:px-5">
          <div className="min-w-0 flex-1 basis-56">
            <p className="font-medium" id={`${name}-${r.id}`}>{r.label}</p>
            {r.locked ? <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><Lock className="size-3.5" aria-hidden="true" />Always asks. This can’t be turned off.</p> : r.choice === "allow" && r.warning && <p className="max-w-[52ch] text-xs text-muted-foreground">{r.warning}</p>}
          </div>
          <div role="radiogroup" aria-labelledby={`${name}-${r.id}`} className="grid grid-cols-3 rounded-md bg-secondary p-0.75 max-sm:w-full">
            {CHOICES.map(([c, label]) => {
              const off = c === "allow" && r.locked;
              return (
                <label key={c} className={cn("relative flex h-8 min-w-20 items-center justify-center rounded-sm px-2.5 font-medium text-muted-foreground transition-colors has-checked:bg-background has-checked:text-foreground has-checked:shadow-sm has-focus-visible:outline-2 has-focus-visible:outline-ring bg-(--bot) dark:bg-(--bot-dark)", off ? "cursor-not-allowed opacity-45" : "hover:text-foreground")}>
                  <input type="radio" name={`${name}-${r.id}`} disabled={off} checked={r.choice === c} onChange={() => onChange(r.id, c)} className="absolute inset-0 cursor-[inherit] opacity-0" />{label}
                </label>
              );
            })}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** What a bot is up to, in one line. */
export function botNow(b: Bot, tasks: { bot_id: string; status: string; title: string }[], over: boolean): { text: string; needsYou: boolean; working: boolean } {
  const mine = tasks.filter((t) => t.bot_id === b.id);
  const waiting = mine.filter((t) => t.status === "waiting");
  const working = mine.filter((t) => t.status === "running" || t.status === "queued");
  if (b.paused) return { text: "Paused. Nothing runs until you start it again.", needsYou: false, working: false };
  if (waiting.length) return { text: waiting.length === 1 ? `Needs you: ${waiting[0]!.title}` : `${waiting.length} tasks need you`, needsYou: true, working: false };
  if (over) return { text: "Reached its limit for today", needsYou: false, working: false };
  if (working.length) return { text: working[0]!.title, needsYou: false, working: true };
  return { text: "Ready", needsYou: false, working: false };
}
export function SpendBar({ bot }: { bot: Bot }) {
  const share = bot.daily_limit_inr ? Math.min(1, bot.spent_today_inr / bot.daily_limit_inr) : 0;
  return (
    <div>
      <div className="flex justify-between gap-3"><span className="text-muted-foreground">Spent today</span><span className="tnum">{inr(Math.round(bot.spent_today_inr * 100) / 100)}{bot.daily_limit_inr ? <span className="text-muted-foreground"> of {inr(bot.daily_limit_inr)}</span> : ""}</span></div>
      {bot.daily_limit_inr !== null && <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-secondary" role="meter" aria-label="Spent today" aria-valuemin={0} aria-valuemax={bot.daily_limit_inr} aria-valuenow={Math.round(bot.spent_today_inr * 100) / 100}><div className={cn("h-full rounded-full transition-[width] duration-500", share >= 1 ? "bg-destructive" : "bg-data")} style={{ width: `${share * 100}%` }} /></div>}
      {bot.unpriced_calls > 0 && <p className="mt-1.5 text-xs text-muted-foreground">Some calls today have no known price, so the real cost is higher.</p>}
    </div>
  );
}
