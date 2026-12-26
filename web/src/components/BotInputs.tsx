import type { BotFields, BotRule, RuleChoice } from "../lib/api";
import { num } from "../lib/format";

export const COLORS = ["#6a4ce2", "#e0663f", "#1a9a8a", "#b83280", "#2038d6", "#8a6d1f"];
const RUN_LIMITS = [2, 5, 10, 25, 50, 100];
const LIMITS = [10, 25, 50, 100, 250, 500, 1000];

/** The name, job, limits and colour of a bot, inside a form. */
export function BotInputs({ value, onChange }: { value: BotFields; onChange: (fields: BotFields) => void }) {
  const including = (all: number[], own: number | null) => [...new Set([...all, ...(own != null ? [own] : [])])].sort((a, b) => a - b);
  const limits = including(LIMITS, value.daily_limit_inr);
  const runLimits = including(RUN_LIMITS, value.run_limit_inr);

  return (
    <>
      <label>
        <span className="lbl">Name</span>
        <input className="field" placeholder="Expenses Bot" maxLength={40} required value={value.name} onChange={(e) => onChange({ ...value, name: e.target.value })} />
      </label>
      <label>
        <span className="lbl">Its job</span>
        <textarea className="field" rows={3} maxLength={500} placeholder="Track my bills and tell me what’s due. Always ask before emailing anyone." value={value.job} onChange={(e) => onChange({ ...value, job: e.target.value })} style={{ paddingTop: 12, resize: "vertical" }} />
      </label>
      <label>
        <span className="lbl">Daily spending limit</span>
        <select className="field" value={value.daily_limit_inr ?? ""} onChange={(e) => onChange({ ...value, daily_limit_inr: e.target.value ? Number(e.target.value) : null })}>
          <option value="">No limit</option>
          {limits.map((n) => <option key={n} value={n}>₹{num(n)} a day</option>)}
        </select>
      </label>
      <label>
        <span className="lbl">Most one task may cost</span>
        <select className="field" value={value.run_limit_inr} onChange={(e) => onChange({ ...value, run_limit_inr: Number(e.target.value) })}>
          {runLimits.map((n) => <option key={n} value={n}>₹{num(n)}</option>)}
        </select>
        <span className="muted small">For open-ended work, like research. It stops there and gives you what it has.</span>
      </label>
      <div role="group" aria-label="Colour" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {COLORS.map((c, i) => (
          <button key={c} type="button" aria-label={`Colour ${i + 1}`} aria-pressed={value.color === c} onClick={() => onChange({ ...value, color: c })} style={{ width: 44, height: 44, borderRadius: 16, background: c, border: "3px solid #fff", outline: value.color === c ? "3px solid var(--ink)" : "none", cursor: "pointer" }} />
        ))}
      </div>
    </>
  );
}

export function Rules({ rules, busy, onChange }: { rules: BotRule[]; busy: boolean; onChange: (id: string, choice: RuleChoice) => void }) {
  return (
    <div>
      {rules.map((r) => (
        <div key={r.id} style={{ padding: "8px 0" }}>
          <label style={{ display: "flex", flexWrap: "wrap", gap: "4px 12px", alignItems: "center" }}>
            <span style={{ flex: "1 1 150px" }}>{r.label}</span>
            <select className="field" style={{ width: "auto", flex: "0 1 170px" }} disabled={busy} value={r.choice} onChange={(e) => onChange(r.id, e.target.value as RuleChoice)}>
              {!r.locked && <option value="allow">Always allow</option>}
              <option value="ask">Ask first</option>
              <option value="never">Never</option>
            </select>
          </label>
          {r.choice === "allow" && r.warning && <p className="small muted">{r.warning}</p>}
        </div>
      ))}
    </div>
  );
}
