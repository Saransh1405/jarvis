import { useState } from "react";
import { Link } from "react-router-dom";
import { fetchSettings, updateSettings, type BriefSections, type UserSettings, type UserSettingsPatch } from "../lib/api";
import { useAuth } from "../lib/auth";
import { compact } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";
import { ErrorNote, Loading, Switch, Toast } from "../components/ui";
import { DEFAULT_BUDGET } from "./Home";

const ZONES = ["Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Europe/London", "Europe/Berlin", "America/New_York", "America/Los_Angeles", "UTC"];
const SECTIONS: [keyof BriefSections, string, string][] = [
  ["reminders", "Reminders", "What’s due today"],
  ["weather", "Weather", "For your city"],
  ["calendar", "Calendar", "Today’s events, once connected in Apps"],
  ["email", "Email", "New unread mail, once connected in Apps"],
];

export default function Settings() {
  const { signOut } = useAuth();
  const { data, setData, error, loading, reload } = useLoad(fetchSettings);
  const { toast, show } = useToast();
  const [budgetDraft, setBudgetDraft] = useState<number | null>(null);

  async function save(patch: UserSettingsPatch, okText = "Saved.") {
    if (!data) return;
    const before = data;
    setData({ ...data, ...patch } as UserSettings);
    try {
      setData(await updateSettings(patch));
      show(okText);
    } catch (e) {
      setData(before);
      show(e instanceof Error ? e.message : "Couldn’t save that.");
    }
  }

  const s = data;
  const budget = budgetDraft ?? (Number(s?.feature_flags?.daily_token_budget) || DEFAULT_BUDGET);
  const quiet = !!(s?.quiet_hours_start && s?.quiet_hours_end);

  return (
    <main className="page">
      <h1>Settings</h1>
      {loading && !s && <Loading />}
      <ErrorNote text={error} retry={reload} />
      {s && (
        <>
          <div className="row mt">
            <section className="card blue" style={{ flex: "1 1 360px" }}>
              <h2>Daily token budget</h2>
              <p style={{ margin: "18px 0 6px", fontFamily: "var(--display)", fontSize: 46, lineHeight: 1.05, fontWeight: 600 }}>
                {compact(budget)} a day
              </p>
              <input
                type="range"
                min={5000}
                max={100000}
                step={5000}
                value={budget}
                aria-label="Daily token budget"
                aria-valuetext={`${compact(budget)} tokens a day`}
                onChange={(e) => setBudgetDraft(Number(e.target.value))}
                onPointerUp={() => budgetDraft != null && void save({ feature_flags: { ...s.feature_flags, daily_token_budget: budgetDraft } }, "Budget saved.")}
                onKeyUp={() => budgetDraft != null && void save({ feature_flags: { ...s.feature_flags, daily_token_budget: budgetDraft } }, "Budget saved.")}
                style={{ width: "100%", accentColor: "#ffd9cd", height: 44 }}
              />
              <p className="muted">Shown on Now and Usage so you can see where you stand.</p>
            </section>

            <section className="card" style={{ flex: "1.3 1 440px", display: "grid", gap: 18 }}>
              <div className="list-row" style={{ border: 0, padding: 0 }}>
                <div style={{ flex: 1 }}>
                  <h3>Morning brief</h3>
                  <p className="muted small">A short summary at the time you choose</p>
                </div>
                <Switch on={s.brief_enabled} label="Morning brief" onChange={(v) => void save({ brief_enabled: v })} />
              </div>
              {s.brief_enabled && (
                <div className="page" style={{ display: "grid", gap: 14 }}>
                  <div>
                    <label className="lbl" htmlFor="brief">Send it at</label>
                    <input id="brief" className="field" type="time" value={s.brief_time_local} onChange={(e) => e.target.value && void save({ brief_time_local: e.target.value })} />
                  </div>
                  <div>
                    <span className="lbl">Include</span>
                    {SECTIONS.map(([key, label, sub]) => (
                      <div key={key} className="list-row" style={{ padding: "8px 0" }}>
                        <div style={{ flex: 1 }}>
                          {label} <span className="muted small">· {sub}</span>
                        </div>
                        <Switch
                          on={!!s.brief_sections?.[key]}
                          label={`Include ${label} in the brief`}
                          onChange={(v) => void save({ brief_sections: { ...s.brief_sections, [key]: v } })}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}
              <div className="list-row" style={{ padding: "14px 0 0" }}>
                <div style={{ flex: 1 }}>
                  <h3>Check-ins</h3>
                  <p className="muted small">Once a day I look at your new email, events and failed tasks, and offer help when it’s worth it. I also suggest routines for what you ask often. I do nothing until you say yes.</p>
                </div>
                <Switch on={s.feature_flags?.check_ins !== false} label="Check-ins" onChange={(v) => void save({ feature_flags: { ...s.feature_flags, check_ins: v } })} />
              </div>
              <div className="list-row" style={{ padding: "14px 0 0" }}>
                <div style={{ flex: 1 }}>
                  <h3>Quiet hours</h3>
                  <p className="muted small">I hold messages until they end</p>
                </div>
                <Switch
                  on={quiet}
                  label="Quiet hours"
                  onChange={(v) => void save(v ? { quiet_hours_start: "23:00", quiet_hours_end: "07:00" } : { quiet_hours_start: null, quiet_hours_end: null })}
                />
              </div>
              {quiet && (
                <div className="page" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 14 }}>
                  <div>
                    <label className="lbl" htmlFor="qs">From</label>
                    <input id="qs" className="field" type="time" value={s.quiet_hours_start ?? ""} onChange={(e) => e.target.value && void save({ quiet_hours_start: e.target.value, quiet_hours_end: s.quiet_hours_end })} />
                  </div>
                  <div>
                    <label className="lbl" htmlFor="qe">Until</label>
                    <input id="qe" className="field" type="time" value={s.quiet_hours_end ?? ""} onChange={(e) => e.target.value && void save({ quiet_hours_start: s.quiet_hours_start, quiet_hours_end: e.target.value })} />
                  </div>
                </div>
              )}
            </section>
          </div>

          <section className="card mt" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 240px), 1fr))", gap: 18 }}>
            <div>
              <label className="lbl" htmlFor="tz">Time zone</label>
              <select id="tz" className="field" value={s.timezone} onChange={(e) => void save({ timezone: e.target.value })}>
                {(ZONES.includes(s.timezone) ? ZONES : [s.timezone, ...ZONES]).map((z) => (
                  <option key={z} value={z}>{z.replace(/_/g, " ")}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="lbl" htmlFor="ch">Send reminders to</label>
              <select id="ch" className="field" value={s.preferred_channel} onChange={(e) => void save({ preferred_channel: e.target.value as "web" | "telegram" })}>
                <option value="telegram">Telegram</option>
                <option value="web">This app</option>
              </select>
            </div>
          </section>

          <section className="card mt between" style={{ alignItems: "center" }}>
            <div>
              <h2>Plan</h2>
              <p className="muted">See what you’ve used today, change plan or cancel.</p>
            </div>
            <Link to="/settings/plans" className="btn go">See plans</Link>
          </section>

          <section className="card mt between" style={{ alignItems: "center" }}>
            <div>
              <h2>AI model</h2>
              <p className="muted">Use your own API key and choose the model I run on.</p>
            </div>
            <Link to="/settings/models" className="btn go">Choose model</Link>
          </section>

          <section className="card mt between" style={{ alignItems: "center" }}>
            <div>
              <h2>Sign out</h2>
              <p className="muted">You’ll need your email and password to come back.</p>
            </div>
            <button className="btn ink" onClick={signOut}>Sign out</button>
          </section>
        </>
      )}
      <Toast text={toast} />
    </main>
  );
}
