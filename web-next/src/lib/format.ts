import type { GitHubTrigger, LinearTrigger, NotionTrigger, PageTrigger, Schedule, Trigger } from "./api";

const LOCALE = "en-IN";
/** Rupees per US dollar. The server counts costs in dollars; its own limits use the same setting. */
export const RATE = Number(import.meta.env.VITE_USD_INR) || 88;
const DAY = 86_400_000;

export const inr = (n: number) => `₹${n.toLocaleString(LOCALE, { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 })}`;
export const num = (n: number) => n.toLocaleString(LOCALE);
export const clock = (d: Date | string) => new Date(d).toLocaleTimeString(LOCALE, { hour: "numeric", minute: "2-digit" });
/** "08:30" as the user reads it. */
export const clockOf = (hhmm: string) => clock(`2000-01-01T${hhmm}`);
export const shortDate = (d: Date | string) => new Date(d).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });

const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
export const daysFromToday = (d: Date | string) => Math.round((midnight(new Date(d)) - midnight(new Date())) / DAY);

export function dayName(d: Date | string): string {
  const off = daysFromToday(d);
  if (off === 0) return "Today";
  if (off === 1) return "Tomorrow";
  if (off === -1) return "Yesterday";
  if (off > 1 && off < 7) return new Date(d).toLocaleDateString(LOCALE, { weekday: "long" });
  return shortDate(d);
}
/** "Tomorrow, 4:00 pm" */
export const when = (d: Date | string) => `${dayName(d)}, ${clock(d)}`;
/** "20 minutes ago" for recent things, a date for older ones. */
export function ago(d: Date | string): string {
  const mins = Math.round((Date.now() - new Date(d).getTime()) / 60_000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 60 * 12 && daysFromToday(d) === 0) return `${Math.round(mins / 60)} h ago`;
  return daysFromToday(d) >= -1 ? when(d) : dayName(d);
}
/** The same, for the middle of a sentence. Months and weekdays keep their capital. */
export const agoInline = (d: Date | string) => ago(d).replace(/^(Just now|Today|Yesterday)/, (w) => w.toLowerCase());
export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export function scheduleText({ days, time }: { days: number[]; time: string }): string {
  const key = [...days].sort().join("");
  const which =
    key === "0123456" ? "Every day" : key === "01234" ? "Weekdays" : key === "56" ? "Weekends" : days.length === 1 ? `Every ${DAY_NAMES[days[0]!]}` : [...days].sort().map((d) => DAYS[d]).join(", ");
  return `${which} at ${clockOf(time)}`;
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
export function triggerText(t: Trigger): string {
  if (t.kind === "page") return pageText(t);
  if (t.kind === "github") return githubText(t);
  if (t.kind === "linear") return linearText(t);
  if (t.kind === "notion") return notionText(t);
  if (t.kind === "webhook") return "When another app calls its address";
  const { from, subject, words } = t;
  const any = (list: string[]) => list.map((w) => `“${w}”`).join(" or ");
  return ["When an email arrives", from.length && ` from ${from.join(" or ")}`, subject.length && ` with ${any(subject)} in the subject`, words.length && `${subject.length ? " and" : ""} with ${any(words)} in it`].filter(Boolean).join("");
}
/** When a routine runs by itself. "" = only when asked. */
export const startText = (r: { schedule: Schedule | null; trigger: Trigger | null }) => (r.schedule ? scheduleText(r.schedule) : r.trigger ? triggerText(r.trigger) : "");

const ZONED_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(Z|[+-]\d{2}:?\d{2})$/;
/** A file is shown by its name. */
const nameOf = (x: unknown): string => (x && typeof x === "object" && "name" in x ? String(x.name) : "");
/** Every detail of a request, ready to read. Left out: "ref", a button's internal number, "reminder_id", since the reminder is named beside it, and "plan", which the server words in the other rows. */
export function argRows(args: Record<string, unknown>, shown: string[] = []): [string, string][] {
  return Object.entries(args)
    .filter(([k, v]) => k !== "ref" && k !== "plan" && k !== "reminder_id" && !shown.includes(k) && v !== "" && v != null && !(Array.isArray(v) && v.length === 0))
    .map(([k, v]) => {
      const label = k.replace(/_/g, " ");
      const item = (x: unknown) => (typeof x === "string" ? (ZONED_TIME.test(x) ? when(x) : x) : nameOf(x) || (x === true ? "Yes" : x === false ? "No" : JSON.stringify(x)));
      return [label.charAt(0).toUpperCase() + label.slice(1), Array.isArray(v) ? v.map(item).join(", ") : item(v)];
    });
}
export const text = (v: unknown): string => (Array.isArray(v) ? v.join(", ") : typeof v === "string" ? v : v == null ? "" : String(v));

const STEP_NAMES: Record<string, string> = {
  chat: "Chat replies", memory_capture: "Saving to memory", summary: "Summing up long chats", daily_brief: "Morning brief", memory_edit: "Editing memory",
  memory_forget: "Forgetting", approval: "After you approve", second_look: "Checking actions", embedding: "Search index", key_check: "Checking your API key",
  image: "Making images", recording: "Listening to recordings", video: "Making videos",
};
export function stepName(s: string): string {
  const plain = s.replace(/_/g, " ");
  return STEP_NAMES[s] ?? plain.charAt(0).toUpperCase() + plain.slice(1);
}

/** The next time a schedule runs, on this device's clock. For the form; saved routines bring the server's answer. */
export function nextRun({ days, time, skip }: { days: number[]; time: string; skip: string[] }): string | null {
  const [h = 0, m = 0] = time.split(":").map(Number);
  for (let i = 0; i < 60; i++) {
    const d = new Date();
    d.setDate(d.getDate() + i);
    d.setHours(h, m, 0, 0);
    if (d.getTime() > Date.now() && days.includes((d.getDay() + 6) % 7) && !skip.some((s) => s.startsWith(d.toLocaleDateString("en-CA")))) return d.toISOString();
  }
  return null;
}
