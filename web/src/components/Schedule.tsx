import { useState } from "react";
import { findDaysOff, type Schedule, type Trigger } from "../lib/api";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const clock = (time: string) => {
  const [h = 0, m = 0] = time.split(":").map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
};
const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD
const dayOff = (d: string) => `${new Date(`${d.slice(0, 10)}T12:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}${d.slice(10)}`;

function scheduleText({ days, time, skip }: Schedule): string {
  const key = [...days].sort().join("");
  const which = key === "0123456" ? "Every day" : key === "01234" ? "Every weekday" : key === "56" ? "Weekends" : [...days].sort().map((d) => DAYS[d]).join(", ");
  const off = skip.filter((d) => d.slice(0, 10) >= today()).length;
  return `${which}, ${clock(time)}${off ? `, except ${off} day${off === 1 ? "" : "s"} off` : ""}`;
}

/** Such as: When an email arrives from acme.com, with “invoice” in the subject */
function triggerText({ from, subject, words }: Trigger): string {
  const any = (list: string[]) => list.map((w) => `“${w}”`).join(" or ");
  return ["When an email arrives", from.length && ` from ${from.join(" or ")}`, subject.length && ` with ${any(subject)} in the subject`, words.length && `${subject.length ? " and" : ""} with ${any(words)} in it`].filter(Boolean).join("");
}

type When = { schedule: Schedule | null; trigger: Trigger | null };
export const startText = ({ schedule, trigger }: When) => (schedule ? scheduleText(schedule) : trigger ? triggerText(trigger) : "Only when you ask");
export const byItself = ({ schedule, trigger }: When) => schedule !== null || trigger !== null;
/** Whether there is something left to fill in. */
export const unfinished = ({ schedule, trigger }: When) => schedule?.days.length === 0 || (trigger !== null && !(trigger.from.length || trigger.subject.length || trigger.words.length));

/** What starts it: only the user, chosen days at one time, or an email. holidays = whose days off to offer looking up. */
export function ScheduleFields({ value: { schedule: value, trigger }, onChange: change, holidays = "" }: { value: When; onChange: (w: When) => void; holidays?: string }) {
  const onChange = (schedule: Schedule) => change({ schedule, trigger: null });
  const listen = (part: Partial<Trigger>) => change({ schedule: null, trigger: { ...NO_EMAILS, ...trigger, ...part } });
  return (
    <>
      <label>
        <span className="lbl">When</span>
        <select className="field" value={value ? "yes" : trigger ? "email" : "no"} onChange={(e) => (e.target.value === "email" ? listen({}) : change({ schedule: e.target.value === "yes" ? { days: [0, 1, 2, 3, 4], time: "08:00", skip: [] } : null, trigger: null }))}>
          <option value="no">Only when I ask</option>
          <option value="yes">On a schedule</option>
          <option value="email">When an email arrives</option>
        </select>
      </label>
      {value && (
        <>
          <div role="group" aria-label="Days" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {DAYS.map((d, i) => (
              <button key={d} type="button" className={value.days.includes(i) ? "btn ink" : "btn quiet"} style={{ padding: "0 14px" }} aria-pressed={value.days.includes(i)} onClick={() => onChange({ ...value, days: value.days.includes(i) ? value.days.filter((x) => x !== i) : [...value.days, i] })}>{d}</button>
            ))}
          </div>
          <label>
            <span className="lbl">Time, in the time zone from Settings</span>
            <input className="field" type="time" required value={value.time} onChange={(e) => onChange({ ...value, time: e.target.value.slice(0, 5) })} />
          </label>
          <DaysOff skip={value.skip} setSkip={(skip) => onChange({ ...value, skip })} holidays={holidays} />
        </>
      )}
      {trigger && (
        <>
          <ListInput label="From, separated by commas" placeholder="asha@example.com, example.com" value={trigger.from} onChange={(from) => listen({ from })} />
          <ListInput label="Subject has, separated by commas" placeholder="invoice, payment due" value={trigger.subject} onChange={(subject) => listen({ subject })} />
          <ListInput label="Email mentions, separated by commas" placeholder="refund" value={trigger.words} onChange={(words) => listen({ words })} />
          <p className="muted small">Fill in at least one. An email must fit every box you fill in. The bot is shown each one, and works on up to 10 an hour. Each counts as one of your tasks for the day.</p>
        </>
      )}
    </>
  );
}

const NO_EMAILS: Trigger = { kind: "email", from: [], subject: [], words: [] };

/** Keeps what you type as it is, commas included, and hands on the list. */
function ListInput({ label, placeholder, value, onChange }: { label: string; placeholder: string; value: string[]; onChange: (list: string[]) => void }) {
  const [text, setText] = useState(value.join(", "));
  return (
    <label>
      <span className="lbl">{label}</span>
      <input className="field" autoCapitalize="none" placeholder={placeholder} value={text} onChange={(e) => { setText(e.target.value); onChange(e.target.value.split(",").map((x) => x.trim()).filter(Boolean)); }} />
    </label>
  );
}

const addDays = (old: string[], more: string[]) => [...new Map([...old, ...more].map((d) => [d.slice(0, 10), d])).values()].sort();

function DaysOff({ skip, setSkip, holidays }: { skip: string[]; setSkip: (days: string[]) => void; holidays: string }) {
  const [day, setDay] = useState("");
  const [about, setAbout] = useState(holidays);
  const [found, setFound] = useState<{ days: string[]; url: string } | null>(null);
  const [looking, setLooking] = useState(false);
  const [problem, setProblem] = useState("");

  async function look() {
    setLooking(true);
    setProblem("");
    setFound(null);
    try {
      const list = await findDaysOff(about.trim());
      if (list.days.length) setFound(list);
      else setProblem("I couldn’t find a list I trust. Try other words, or add the days yourself.");
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Couldn’t look up those days.");
    } finally {
      setLooking(false);
    }
  }

  return (
    <details open={skip.length > 0 || !!holidays || undefined}>
      <summary style={{ cursor: "pointer", lineHeight: "44px" }}>Days off (optional)</summary>
      <div style={{ display: "grid", gap: 12 }}>
        {holidays && skip.length === 0 && <p className="muted small">You asked it to skip holidays. Look up the dates here, or it will run on them too.</p>}
        {skip.map((d) => (
          <div key={d} className="between" style={{ flexWrap: "nowrap", gap: 10 }}>
            <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{dayOff(d)}</span>
            <button type="button" className="btn quiet" style={{ flex: "none" }} aria-label={`Remove ${dayOff(d)}`} onClick={() => setSkip(skip.filter((x) => x !== d))}>Remove</button>
          </div>
        ))}
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <input className="field" style={{ flex: "1 1 160px", width: "auto" }} type="date" aria-label="A day off" min={today()} value={day} onChange={(e) => setDay(e.target.value)} />
          <button type="button" className="btn quiet" disabled={!day} onClick={() => { setSkip(addDays(skip, [day])); setDay(""); }}>Add day</button>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <input className="field" style={{ flex: "1 1 160px", width: "auto" }} aria-label="Look up holidays for" placeholder="NSE stock market" maxLength={100} value={about}
            onChange={(e) => setAbout(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault(); // or it would save the whole form
              if (!looking && about.trim().length >= 2) void look();
            }}
          />
          <button type="button" className="btn quiet" disabled={looking || about.trim().length < 2} onClick={() => void look()}>{looking ? "Looking…" : "Find holidays"}</button>
        </div>
        {problem && <p role="alert" className="error">{problem}</p>}
        {found && (
          <div className="card" style={{ background: "#e9eef8", boxShadow: "none" }}>
            <h3>Is this list right?</h3>
            <ul style={{ margin: "8px 0", paddingLeft: 20 }}>{found.days.map((d) => <li key={d}>{dayOff(d)}</li>)}</ul>
            <p className="small muted" style={{ marginBottom: 12, overflowWrap: "anywhere" }}>From <a href={found.url} target="_blank" rel="noopener noreferrer">{found.url}</a>. Check it before you add it.</p>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button type="button" className="btn ink" onClick={() => { setSkip(addDays(skip, found.days)); setFound(null); }}>Add these {found.days.length} days</button>
              <button type="button" className="btn quiet" onClick={() => setFound(null)}>Don’t add</button>
            </div>
          </div>
        )}
      </div>
    </details>
  );
}
