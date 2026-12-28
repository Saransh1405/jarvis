import { useState } from "react";
import { findDaysOff, type EmailTrigger, type GitHubTrigger, type LinearTrigger, type NotionTrigger, type PageTrigger, type Schedule, type Trigger } from "../lib/api";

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

/** Such as: When the price on shop.example/chair drops to 5,000 or less */
function pageText({ url, watch, words, below }: PageTrigger): string {
  const where = url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/(\?.*)?$/, "").slice(0, 60) || "a web page";
  if (watch === "price") return `When the price on ${where} changes`;
  if (watch === "drop") return `When the price on ${where} drops${below ? ` to ${below.toLocaleString("en-IN")} or less` : ""}`;
  return `When something new${words.length ? ` with ${words.map((w) => `“${w}”`).join(" or ")}` : ""} appears on ${where}`;
}

/** Such as: When an issue in Linear moves to “Done” in the team Web */
function linearText({ watch, status, team, words }: LinearTrigger): string {
  const what = watch === "new" ? "When a new issue is made in Linear" : watch === "assigned" ? "When an issue in Linear is assigned to you" : `When an issue in Linear moves to ${status ? `“${status}”` : "a status"}`;
  return `${what}${team ? ` in the team ${team}` : ""}${words.length ? ` with ${words.map((w) => `“${w}”`).join(" or ")} in the title` : ""}`;
}

/** Such as: When a pull request is opened on GitHub, in acme/web */
function githubText({ watch, repo, branch, words }: GitHubTrigger): string {
  const what = { pull: "a pull request is opened on GitHub", review_asked: "someone asks for your review on GitHub", review: "someone reviews a pull request on GitHub", issue: "a new issue is made on GitHub", assigned: "an issue on GitHub is assigned to you", comment: "someone comments on an issue or pull request on GitHub", failed: "checks fail on GitHub" }[watch];
  return `When ${what}${branch ? ` on the branch ${branch}` : ""}${words.length ? ` with ${words.map((w) => `“${w}”`).join(" or ")} in the title` : ""}${repo ? `, in ${repo}` : ""}`;
}

/** Such as: When something new is in “Leads” in Notion. The name is in the link. */
function notionText({ watch, url }: NotionTrigger): string {
  const last = decodeURI(url.replace(/%(?![0-9a-f]{2})/gi, "%25")).split(/[?#]/)[0]!.split("/").pop() ?? "";
  const found = last.match(/^(.+)-(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i);
  const name = found ? `“${found[1]!.replace(/-+/g, " ").slice(0, 60)}”` : "";
  return watch === "change" ? `When ${name || "a page"} changes in Notion` : watch === "comment" ? `When someone comments on ${name || "a page"} in Notion` : `When something new is in ${name || "a database"} in Notion`;
}

/** Such as: When an email arrives from acme.com, with “invoice” in the subject */
function triggerText(t: Trigger): string {
  if (t.kind === "page") return pageText(t);
  if (t.kind === "github") return githubText(t);
  if (t.kind === "linear") return linearText(t);
  if (t.kind === "notion") return notionText(t);
  if (t.kind === "webhook") return "When another app calls its address";
  const { from, subject, words } = t;
  const any = (list: string[]) => list.map((w) => `“${w}”`).join(" or ");
  return ["When an email arrives", from.length && ` from ${from.join(" or ")}`, subject.length && ` with ${any(subject)} in the subject`, words.length && `${subject.length ? " and" : ""} with ${any(words)} in it`].filter(Boolean).join("");
}

type When = { schedule: Schedule | null; trigger: Trigger | null };
export const startText = ({ schedule, trigger }: When) => (schedule ? scheduleText(schedule) : trigger ? triggerText(trigger) : "Only when you ask");
export const byItself = ({ schedule, trigger }: When) => schedule !== null || trigger !== null;
/** Whether there is something left to fill in. */
export const unfinished = ({ schedule, trigger }: When) => schedule?.days.length === 0 || ((trigger?.kind === "page" || trigger?.kind === "notion") && !trigger.url.trim()) || (trigger?.kind === "linear" && trigger.watch === "status" && !trigger.status.trim()) || (trigger?.kind === "email" && !(trigger.from.length || trigger.subject.length || trigger.words.length));

/** What starts it: only the user, chosen days at one time, an email, a web page, GitHub, Linear, Notion or another app. holidays = whose days off to offer looking up. */
export function ScheduleFields({ value: { schedule: value, trigger }, onChange: change, holidays = "" }: { value: When; onChange: (w: When) => void; holidays?: string }) {
  const onChange = (schedule: Schedule) => change({ schedule, trigger: null });
  const email = trigger?.kind === "email" ? trigger : null;
  const page = trigger?.kind === "page" ? trigger : null;
  const t = trigger?.kind === "github" ? trigger : null;
  const linear = trigger?.kind === "linear" ? trigger : null;
  const notion = trigger?.kind === "notion" ? trigger : null;
  const hub = (part: Partial<GitHubTrigger>) => change({ schedule: null, trigger: { ...NO_GITHUB, ...t, ...part } });
  const follow = (part: Partial<LinearTrigger>) => change({ schedule: null, trigger: { ...NO_ISSUES, ...linear, ...part } });
  const note = (part: Partial<NotionTrigger>) => change({ schedule: null, trigger: { ...NO_NOTION, ...notion, ...part } });
  const listen = (part: Partial<EmailTrigger>) => change({ schedule: null, trigger: { ...NO_EMAILS, ...email, ...part } });
  const watch = (part: Partial<PageTrigger>) => change({ schedule: null, trigger: { ...NO_PAGE, ...page, ...part } });
  return (
    <>
      <label>
        <span className="lbl">When</span>
        <select className="field" value={value ? "yes" : (trigger?.kind ?? "no")} onChange={(e) => (e.target.value === "email" ? listen({}) : e.target.value === "page" ? watch({}) : e.target.value === "github" ? hub({}) : e.target.value === "linear" ? follow({}) : e.target.value === "notion" ? note({}) : e.target.value === "webhook" ? change({ schedule: null, trigger: { kind: "webhook" } }) : change({ schedule: e.target.value === "yes" ? { days: [0, 1, 2, 3, 4], time: "08:00", skip: [] } : null, trigger: null }))}>
          <option value="no">Only when I ask</option>
          <option value="yes">On a schedule</option>
          <option value="email">When an email arrives</option>
          <option value="page">When a web page or price changes</option>
          <option value="github">When something happens on GitHub</option>
          <option value="linear">When something happens in Linear</option>
          <option value="notion">When something changes in Notion</option>
          <option value="webhook">When another app calls it</option>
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
      {trigger?.kind === "webhook" && <p className="muted small">For any app or website that can send a webhook, such as a shop, a form, Sentry or Zapier. You get the address to give it after you save. The bot is shown what was sent, and works on up to 10 an hour. Each counts as one of your tasks for the day.</p>}
      {t && (
        <>
          <label>
            <span className="lbl">Start when</span>
            <select className="field" value={t.watch} onChange={(e) => hub({ watch: e.target.value as GitHubTrigger["watch"], branch: "", words: e.target.value === "failed" ? [] : t.words })}>
              <option value="pull">A pull request is opened</option>
              <option value="review_asked">Someone asks for your review</option>
              <option value="review">Someone reviews a pull request</option>
              <option value="issue">A new issue is made</option>
              <option value="assigned">An issue is assigned to you</option>
              <option value="comment">Someone comments</option>
              <option value="failed">Checks fail, such as tests</option>
            </select>
          </label>
          <label>
            <span className="lbl">Only in this repository (optional)</span>
            <input className="field" autoCapitalize="none" maxLength={300} placeholder="acme/web" value={t.repo} onChange={(e) => hub({ repo: e.target.value })} />
          </label>
          {t.watch === "failed" ? (
            <label>
              <span className="lbl">Only on this branch (optional)</span>
              <input className="field" autoCapitalize="none" maxLength={200} placeholder="main" value={t.branch} onChange={(e) => hub({ branch: e.target.value })} />
            </label>
          ) : (
            <ListInput label="Only if the title mentions (optional), separated by commas" placeholder="bug, crash" value={t.words} onChange={(words) => hub({ words })} />
          )}
          <p className="muted small">Needs GitHub connected in Apps, with the repository chosen there. It starts within about a minute. {t.watch === "review" || t.watch === "comment" ? "Comments by other bots don’t count. " : ""}{t.watch === "pull" ? "A draft counts once it’s ready for review. " : ""}{t.watch === "assigned" || t.watch === "review_asked" || t.watch === "failed" ? "" : "In a public repository, anyone can start it. "}{OWN}</p>
        </>
      )}
      {linear && (
        <>
          <label>
            <span className="lbl">Start when</span>
            <select className="field" value={linear.watch} onChange={(e) => follow({ watch: e.target.value as LinearTrigger["watch"], status: "" })}>
              <option value="new">A new issue is made</option>
              <option value="assigned">An issue is assigned to you</option>
              <option value="status">An issue moves to a status</option>
            </select>
          </label>
          {linear.watch === "status" && (
            <label>
              <span className="lbl">Which status</span>
              <input className="field" maxLength={80} placeholder="Done" value={linear.status} onChange={(e) => follow({ status: e.target.value })} />
            </label>
          )}
          <label>
            <span className="lbl">Only in this team (optional)</span>
            <input className="field" maxLength={80} placeholder="Web" value={linear.team} onChange={(e) => follow({ team: e.target.value })} />
          </label>
          <ListInput label="Only if the title mentions (optional), separated by commas" placeholder="bug, crash" value={linear.words} onChange={(words) => follow({ words })} />
          <p className="muted small">Needs Linear connected in Apps. Jarvis looks every 2 minutes. {OWN}</p>
        </>
      )}
      {notion && (
        <>
          <label>
            <span className="lbl">Start when</span>
            <select className="field" value={notion.watch} onChange={(e) => note({ watch: e.target.value as NotionTrigger["watch"] })}>
              <option value="new">Something new is in a database</option>
              <option value="change">A page changes</option>
              <option value="comment">Someone comments on a page</option>
            </select>
          </label>
          <label>
            <span className="lbl">{notion.watch === "new" ? "Link of the database, or of one view of it" : "Link of the page"}</span>
            <input className="field" inputMode="url" autoCapitalize="none" maxLength={500} placeholder="https://www.notion.so/…" value={notion.url} onChange={(e) => note({ url: e.target.value })} />
          </label>
          <p className="muted small">Needs Notion connected in Apps. {notion.watch === "comment" ? "Jarvis looks every 2 minutes. Replies count too, and so do your own comments." : `${notion.watch === "change" ? "Comments don’t count as a change. " : ""}Jarvis looks every 2 minutes, and waits until nobody has typed for a moment.`} {OWN}</p>
        </>
      )}
      {page && (
        <>
          <label>
            <span className="lbl">Web address of the page</span>
            <input className="field" inputMode="url" autoCapitalize="none" placeholder="https://example.com/laptop" value={page.url} onChange={(e) => watch({ url: e.target.value })} />
          </label>
          <label>
            <span className="lbl">Start when</span>
            <select className="field" value={page.watch} onChange={(e) => watch({ watch: e.target.value as PageTrigger["watch"], words: [], below: null })}>
              <option value="new">Something new appears on it</option>
              <option value="drop">The price drops</option>
              <option value="price">The price goes up or down</option>
            </select>
          </label>
          {page.watch === "new" && <ListInput label="Only if the new part mentions (optional), separated by commas" placeholder="in stock, designer" value={page.words} onChange={(words) => watch({ words })} />}
          {page.watch === "drop" && (
            <label>
              <span className="lbl">To this price or less (optional)</span>
              <input className="field" type="number" min="0.01" step="any" placeholder="65000" value={page.below ?? ""} onChange={(e) => watch({ below: Number(e.target.value) > 0 ? Number(e.target.value) : null })} />
            </label>
          )}
          <p className="muted small">Public pages only. Jarvis looks every 15 minutes. {page.watch === "new" ? "Changed numbers and dates alone don’t count, unless they are beside your words." : "Once it’s on, the routine shows the price Jarvis found. Check that it’s the right one."} Each start counts as one of your tasks for the day.</p>
        </>
      )}
      {email && (
        <>
          <ListInput label="From, separated by commas" placeholder="asha@example.com, example.com" value={email.from} onChange={(from) => listen({ from })} />
          <ListInput label="Subject has, separated by commas" placeholder="invoice, payment due" value={email.subject} onChange={(subject) => listen({ subject })} />
          <ListInput label="Email mentions, separated by commas" placeholder="refund" value={email.words} onChange={(words) => listen({ words })} />
          <p className="muted small">Fill in at least one. An email must fit every box you fill in. The bot is shown each one, and works on up to 10 an hour. Each counts as one of your tasks for the day.</p>
        </>
      )}
    </>
  );
}

const NO_EMAILS: EmailTrigger = { kind: "email", from: [], subject: [], words: [] };
const NO_GITHUB: GitHubTrigger = { kind: "github", watch: "pull", repo: "", branch: "", words: [] };
const NO_ISSUES: LinearTrigger = { kind: "linear", watch: "new", status: "", team: "", words: [] };
const NO_NOTION: NotionTrigger = { kind: "notion", watch: "new", url: "" };
const OWN = "What Jarvis changes there itself never starts it. It works on up to 10 an hour, and each counts as one of your tasks for the day.";
const NO_PAGE: PageTrigger = { kind: "page", url: "", watch: "new", words: [], below: null };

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
