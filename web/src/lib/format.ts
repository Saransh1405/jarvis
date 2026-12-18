// Formatting helpers. Costs are stored in USD; we show rupees using an approximate rate.
const RATE = Number(import.meta.env.VITE_USD_INR) || 88;

export const inr = (usd: number): string => {
  const v = usd * RATE;
  if (v > 0 && v < 1) return `₹${v.toFixed(2)}`;
  return `₹${Math.round(v).toLocaleString("en-IN")}`;
};
export const num = (n: number): string => n.toLocaleString("en-IN");
export const compact = (n: number): string =>
  n >= 100000 ? `${(n / 100000).toFixed(1)} lakh` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);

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
  })[s] ?? s.replace(/_/g, " ");
