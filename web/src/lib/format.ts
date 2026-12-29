// Formatting helpers. Costs are stored in USD; we show rupees using an approximate rate.
export const RATE = Number(import.meta.env.VITE_USD_INR) || 88;

export const inr = (usd: number): string => {
  const v = usd * RATE;
  if (v > 0 && v < 1) return `₹${v.toFixed(2)}`;
  return `₹${Math.round(v).toLocaleString("en-IN")}`;
};
export const num = (n: number): string => n.toLocaleString("en-IN");
export const compact = (n: number): string =>
  n >= 100000 ? `${(n / 100000).toFixed(1)} lakh` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);

export const time = (iso: string): string => new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

export function when(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() - day.getTime()) / 86400000);
  const time = d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  if (diff === 0) return `Today, ${time}`;
  if (diff === 1) return `Tomorrow, ${time}`;
  if (diff === -1) return `Yesterday, ${time}`;
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }) + `, ${time}`;
}

const ZONED_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(Z|[+-]\d{2}:?\d{2})$/;

/** Everything an approval will do. Left out: "ref", a button’s internal number, and "plan", which the server words in the other lines. */
export function argRows(args: Record<string, unknown>): [string, string][] {
  return Object.entries(args)
    .filter(([k, v]) => k !== "ref" && k !== "plan" && v !== "" && v != null && !(Array.isArray(v) && v.length === 0))
    .map(([k, v]) => {
      const text = Array.isArray(v) ? v.map((x: unknown) => (x && typeof x === "object" && "name" in x ? String(x.name) : String(x))).join(", ") : typeof v === "string" ? (ZONED_TIME.test(v) ? when(v) : v) : JSON.stringify(v);
      const label = k.replace(/_/g, " ");
      return [label.charAt(0).toUpperCase() + label.slice(1), text];
    });
}

/** The same, one detail per line. */
export const describeArgs = (args: Record<string, unknown>): string =>
  argRows(args).map(([label, text]) => `${label}:${text.includes("\n") ? "\n" : " "}${text}`).join("\n") || "No details.";

export function greeting(): string {
  const h = new Date().getHours();
  if (h < 5) return "Up late";
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}

export const stepName = (s: string): string =>
  ({
    chat: "Chat replies",
    memory_capture: "Saving to memory",
    summary: "Summing up long chats",
    daily_brief: "Morning brief",
    memory_edit: "Editing memory",
    memory_forget: "Forgetting",
    approval: "After you approve",
    embedding: "Search index",
    key_check: "Checking your API key",
  })[s] ?? s.replace(/_/g, " ");
