import type { BotRule, Plan, PlanId } from "./types";

/** Stored colour, its name, and the shade dark mode shows. */
export const BOT_COLORS = [
  ["#2038d6", "Cobalt", "#4f90f8"], ["#6a4ce2", "Violet", "#9470f6"], ["#0f766e", "Teal", "#54b9a7"], ["#a62d73", "Magenta", "#ee559f"], ["#7a6117", "Olive", "#b9ad4c"], ["#475069", "Slate", "#a6a4a2"],
] as const;

export const PITCH: Record<PlanId, string> = {
  free: "Try Jarvis on a few errands a day.",
  own_key: "Bring your own AI key and pay the provider directly.",
  pro: "Everything, including a browser for your bots.",
};
/** For the public page, where nobody is signed in. Same numbers as python/jarvis_ai/billing/plans.py. */
export const PLANS: Plan[] = [
  { id: "free", name: "Free", price_inr: 0, messages: 20, searches: 3, tasks: 2, routines: 2, browser_hours: 0 },
  { id: "own_key", name: "Own key", price_inr: 199, messages: 300, searches: 20, tasks: 10, routines: 10, browser_hours: 0 },
  { id: "pro", name: "Pro", price_inr: 499, messages: 100, searches: 20, tasks: 10, routines: 30, browser_hours: 5 },
];

/** What a new bot starts with. Same list as python/jarvis_ai/policy/rules.py; saved bots bring their own. */
export const RULES: BotRule[] = (
  [
    ["send_email", "Send emails", "ask", false, "An email or web page it reads could trick it into sending something."],
    ["read_email", "Read your email", "allow"],
    ["add_events", "Add calendar events", "ask", false, "Guests you name get an invitation straight away."],
    ["read_calendar", "See your calendar", "allow"],
    ["web", "Search the web and read pages", "allow"],
    ["browser", "Use its browser", "allow", false, "A website could trick it into typing something private. Before it sends or books, it asks."],
    ["browser_submit", "Send, buy or book on websites", "ask", true],
    ["github_read", "See your GitHub", "allow"],
    ["github_review", "Comment and review on GitHub", "ask", false, "Something it reads on GitHub could trick it into posting under your name."],
    ["github_issues", "Create and change GitHub issues", "ask", false, "Something it reads on GitHub could trick it into changing an issue."],
    ["set_reminders", "Set reminders", "ask"],
    ["cancel_reminders", "Cancel reminders", "ask"],
    ["save_notes", "Save notes", "ask"],
    ["forget", "Forget one memory", "ask"],
    ["forget_all", "Forget everything", "ask", true],
    ["save_skills", "Save skills and routines", "ask", true],
    ["change_bots", "Set up and change bots", "ask", true],
  ] as const
).map(([id, label, choice, locked = false, warning = ""]) => ({ id, label, choice, locked, warning }));
