import type { AppInfo, BotRule, Plan, PlanId } from "./types";

/** Stored colour, its name, and the shade dark mode shows. */
export const BOT_COLORS = [
  ["#2038d6", "Cobalt", "#4f90f8"], ["#6a4ce2", "Violet", "#9470f6"], ["#0f766e", "Teal", "#54b9a7"], ["#a62d73", "Magenta", "#ee559f"], ["#7a6117", "Olive", "#b9ad4c"], ["#475069", "Slate", "#a6a4a2"],
] as const;

export const PITCH: Record<PlanId, string> = {
  free: "Try Jarvis on a few errands a day.",
  own_key: "Bring your own AI key and pay the provider directly.",
  pro: "More of everything, and a browser for your bots.",
  max: "The highest limits, and videos made for you.",
};
/** For the public page, where nobody is signed in. Same numbers as python/jarvis_ai/billing/plans.py.
 * Max, recordings and videos are left out until the live server has them set up (docs/Video_Setup.md). */
export const PLANS: Plan[] = [
  { id: "free", name: "Free", price_inr: 0, messages: 20, searches: 3, tasks: 2, routines: 2, browser_hours: 0, file_mb: 10, space_mb: 200, pages: 20, images: 2, recording_minutes: 0, longest_recording: 0, videos: 0 },
  { id: "own_key", name: "Own key", price_inr: 199, messages: 300, searches: 20, tasks: 10, routines: 10, browser_hours: 0, file_mb: 25, space_mb: 2000, pages: 100, images: 10, recording_minutes: 0, longest_recording: 0, videos: 0 },
  { id: "pro", name: "Pro", price_inr: 499, messages: 100, searches: 20, tasks: 10, routines: 30, browser_hours: 5, file_mb: 50, space_mb: 10000, pages: 50, images: 30, recording_minutes: 0, longest_recording: 0, videos: 0 },
];

/** What a new bot starts with. Same list as python/jarvis_ai/policy/rules.py, where connected apps add their own; saved bots bring theirs. */
export const RULES: BotRule[] = (
  [
    ["send_email", "Send emails", "ask", false, "An email or web page it reads could trick it into sending something. It still asks before it sends a file."],
    ["read_email", "Read your email", "allow"],
    ["add_events", "Add calendar events", "ask", false, "Guests you name get an invitation straight away."],
    ["read_calendar", "See your calendar", "allow"],
    ["web", "Search the web and read pages", "allow"],
    ["browser", "Use its browser", "allow", false, "A website could trick it into typing something private. Before it sends or books, it asks."],
    ["browser_submit", "Send, buy or book on websites", "ask", true],
    ["sign_in", "Sign in with your saved logins", "ask", false, "Only with the logins you let this bot use, and only on their own websites."],
    ["api_get", "Read from services with your API keys", "allow"],
    ["api_send", "Change things with your API keys", "ask", true],
    ["own_look", "Look things up in apps you added", "allow"],
    ["own_change", "Change things in apps you added", "ask", true],
    ["set_reminders", "Set reminders", "ask"],
    ["cancel_reminders", "Cancel reminders", "ask"],
    ["save_notes", "Save notes", "ask"],
    ["forget", "Forget one memory", "ask"],
    ["forget_all", "Forget everything", "ask", true],
    ["save_skills", "Save skills and routines", "ask", true],
    ["change_bots", "Set up and change bots", "ask", true],
  ] as const
).map(([id, label, choice, locked = false, warning = ""]) => ({ id, label, choice, locked, warning }));

/** The apps built in here. Every other one is described by the server. */
export const OWN_APPS: Record<"calendar" | "gmail" | "telegram", AppInfo> = {
  calendar: { name: "Google Calendar", about: "Find free times and add events", can: ["See your events and when you’re free", "Add events, after you say yes"], wont: ["Invite anyone without asking you"], lose: "Jarvis can’t see your events or find free times until you connect it again. Events it added stay." },
  gmail: { name: "Gmail", about: "Find bills, sum up threads and write replies", can: ["Read and search your email, and open its files, when a task needs it", "Send an email with files, after you say yes"], wont: ["Send anything without asking you"], lose: "Tasks and routines that read your email will stop until you connect it again." },
  telegram: { name: "Telegram", about: "Get reminders and results on your phone", can: ["Send your reminders, morning brief and routine results", "Take new requests from you"], wont: ["See your other Telegram chats"], lose: "Reminders and results will only show up here." },
};
