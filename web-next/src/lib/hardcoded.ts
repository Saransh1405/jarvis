// Sample answers for every backend call, used only when VITE_SHOW_HARDCODED_UI=true.
// Changes last until the page is reloaded. Nothing here reaches the network.
import type {
  StoredFile, Billing, Bot, BotRule, Skill, ChatMessage, AppStatus, GoogleStatus, MemoryItem, ModelKeys, ModelTier, NotificationItem, PendingAction, Plan,
  Report, ReminderItem, Suggestion, TaskItem, TaskStatus, TaskStepItem, TelegramStatus, UsageDay, UsageSummary, UserSettings,
} from "./api";

const MIN = 60_000;
const DAY = 24 * 60 * MIN;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
const ahead = (ms: number) => new Date(Date.now() + ms).toISOString();
/** A clock time some days from now, in the user's own time zone. */
function at(days: number, hour: number, minute = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  d.setHours(hour, minute, 0, 0);
  return d.toISOString();
}
let lastId = 0;
const newId = (kind: string) => `${kind}-${++lastId}`;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ---------- sample data ----------

let settings: UserSettings = {
  user_id: "sample", timezone: "Asia/Kolkata", locale: "en-IN", preferred_channel: "web",
  quiet_hours_start: "23:00", quiet_hours_end: "07:00", brief_enabled: true, brief_time_local: "08:00",
  brief_sections: { reminders: true, calendar: true, email: true, weather: false },
  feature_flags: { daily_token_budget: 40000 },
};

const reminders: ReminderItem[] = [
  ["Call the bank about the card", ahead(90 * MIN), false],
  ["Water the plants", at(1, 19), true],
  ["Pay the electricity bill", at(2, 10), false],
  ["Send Nisha the signed contract", at(4, 9, 30), false],
].map(([message, due_at, recurring], i) => ({
  id: `rem-${i}`, message: message as string, due_at: due_at as string, recurring: recurring as boolean,
  timezone: "Asia/Kolkata", status: "scheduled", done: false,
}));

const notifications: NotificationItem[] = [
  ["task", "I need your OK to reply to Arjun about the rent.", 20 * MIN],
  ["brief", "Good morning. Two reminders today, and one task needs you.", 5 * 60 * MIN],
  ["reminder", "Bills due this week: electricity on Monday, broadband on Thursday.", DAY],
].map(([kind, body, before], i) => ({
  id: `note-${i}`, kind: kind as string, body: body as string, channel: "web", status: "sent", ref_id: null, error: null,
  created_at: ago(before as number), sent_at: ago(before as number),
}));

// Same rules as python/jarvis_ai/policy/rules.py.
const RULES: BotRule[] = [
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
].map(([id, label, choice, locked, warning]) => ({ id, label, choice, locked: !!locked, warning: warning ?? "" }) as BotRule);
const TEMPLATES = [
  { id: "pull-request-reviewer", name: "Pull Request Reviewer", about: "Reads each new pull request and writes a review for you to approve", needs: ["github_read", "github_review"], questions: [] },
  { id: "marketing", name: "Marketing Bot", about: "Writes three posts a week for your business, ready to publish", needs: ["web"], questions: [{ text: "What do you sell, and to whom?", example: "Handmade office chairs, to small companies in Pune" }] },
  { id: "inbox-helper", name: "Inbox Helper", about: "Sorts your new email each morning and writes replies for you to check", needs: ["read_email", "send_email"], questions: [] },
];
const RULE_FOR: Record<string, string> = { send_email: "send_email", create_calendar_event: "add_events", github_comment: "github_review", github_review: "github_review", github_create_issue: "github_issues", github_change_issue: "github_issues" };
const withRules = (rules: BotRule[], changed: Record<string, BotRule["choice"]>) => rules.map((r) => ({ ...r, choice: changed[r.id] ?? r.choice }));

// The main bot's chats, memories and tasks have no bot id, as on the real server.
let bots: Bot[] = [
  { id: "jarvis", name: "Jarvis", job: "", color: "#2038d6", is_main: true, paused: false, daily_limit_inr: null, run_limit_inr: 10, spent_today_inr: 4.6, unpriced_calls: 0, rules: RULES },
  { id: "launch", name: "Launch Bot", job: "Keeps the product launch on schedule and drafts its emails", color: "#e0663f", is_main: false, paused: false, daily_limit_inr: 50, run_limit_inr: 10, spent_today_inr: 42.3, unpriced_calls: 0, rules: RULES },
  { id: "inbox", name: "Inbox Bot", job: "Keeps my inbox tidy and sums up what matters", color: "#1a9a8a", is_main: false, paused: true, daily_limit_inr: 25, run_limit_inr: 5, spent_today_inr: 0, unpriced_calls: 0, rules: RULES },
];
const scopeOf = (id: unknown) => (id && !bots.some((b) => b.id === id && b.is_main) ? String(id) : null);
/** Why this bot can't work right now, if it can't. */
function botProblem(scope: string | null): string | null {
  const b = bots.find((x) => (scope ? x.id === scope : x.is_main));
  if (!b) return "bot not found";
  if (b.paused) return `${b.name} is paused. Start it again in Bots.`;
  if (b.daily_limit_inr != null && b.spent_today_inr >= b.daily_limit_inr) return `${b.name} has reached its limit of ₹${b.daily_limit_inr} for today. It can carry on after midnight, or you can raise the limit in Bots.`;
  return null;
}

let memories: MemoryItem[] = [
  ["fact", "Launches go out on Thursdays at 11:00 am.", "chat", 3, "launch"],
  ["person", "Rahul reviews anything customers will read.", "chat", 6, "launch"],
  ["preference", "You prefer trains to flights when the trip is under 12 hours.", "chat", 2],
  ["person", "Nisha runs the vendor contracts.", "chat", 4],
  ["person", "Arjun is your landlord. Rent goes out on the 1st.", "chat", 9],
  ["goal", "You want to run a half marathon in March.", "chat", 12],
  ["fact", "You’re vegetarian and allergic to peanuts.", "manual", 20],
  ["episode", "You visited Goa with your sister last year and liked Assagao.", "chat", 31],
].map(([kind, content, source, days, bot], i) => ({
  id: `mem-${i}`, kind: kind as string, content: content as string, source: source as string,
  importance: 0.7, confidence: 0.9, created_at: ago((days as number) * DAY), updated_at: null, bot_id: (bot as string | undefined) ?? null,
}));

type Chat = { id: string; title: string; updated_at: string; messages: ChatMessage[]; bot?: string | null; /** The bots of a group chat. */ group?: string[] };
const chat = (id: string, title: string, updated_at: string, ...said: string[]): Chat => ({
  id, title, updated_at, messages: said.map((content, i) => ({ id: `${id}-${i}`, role: i % 2 ? "assistant" : "user", content })),
});
let chats: Chat[] = [
  { ...chat("launch-email", "Launch email draft", ago(2 * 60 * MIN), "Where are we with the launch email?", "The draft is ready. Rahul reviews it on Monday, and it goes out on Thursday at 11:00 am."), bot: "launch" },
  chat("goa-trains", "Trains to Goa in March", ago(40 * MIN), "Which trains go from Bangalore to Goa on 13 March?",
    "The evening sleeper fits your day best: it leaves at 8:10 pm and arrives by 10 am.\n\nSources: [Train timetable](https://example.com/trains)",
    "Is it cheaper than flying?", "Yes, by about ₹2,900 each way for a sleeper berth."),
  chat("tip", "18% of 2,450", ago(DAY), "What is 18% of 2,450?", "18% of 2,450 is 441."),
  chat("diet", "Dinner ideas", ago(3 * DAY), "Give me three quick dinner ideas", "1. Paneer and pepper stir-fry\n2. Lemon rice with a cucumber salad\n3. Masala omelette on toast\n\nAll of them take under 25 minutes, and none have peanuts."),
];

const step = (name: string, model_tier: ModelTier, tokens: number, status: TaskStepItem["status"] = "done", tool: string | null = null): TaskStepItem => ({
  id: newId("step"), idx: 0, name, model_tier, tool, status, output: null, calls: status === "done" && model_tier !== "none" ? 1 : 0,
  input_tokens: Math.round(tokens * 0.8), output_tokens: Math.round(tokens * 0.2), tokens, cost_usd: tokens * 0.0000009,
  started_at: null, finished_at: null,
});
function task(id: string, title: string, status: TaskStatus, created_at: string, steps: TaskStepItem[], more: Partial<TaskItem> = {}): TaskItem {
  return withTotals({
    id, title, request: title, status, bot_id: null, source: "web", skill_id: null, result: null, error: null, sources: [], tokens: 0, cost_usd: 0,
    steps: steps.map((s, idx) => ({ ...s, idx })), pending_action: null, watching: null, goal: null, created_at, updated_at: created_at, started_at: created_at,
    finished_at: status === "done" || status === "failed" ? created_at : null, ...more,
  });
}
function withTotals(t: TaskItem): TaskItem {
  const tokens = t.steps.reduce((sum, s) => sum + (s.status === "done" ? s.tokens : 0), 0);
  return { ...t, tokens, cost_usd: tokens * 0.0000009 };
}

let suggestions: Suggestion[] = [
  { id: "sug-mail", bot_id: null, topic: "email", title: "Reply to Meera about the head count", text: "She asked whether 30 people is right and is waiting to book the hall.", request: "Draft a short reply to this email that confirms the number of people.", days: null, time: null, created_at: ago(2 * 60 * MIN) },
  { id: "sug-routine", bot_id: null, topic: "routine", title: "Bills due this week", text: "You asked for this on 3 days lately. I could do it by itself every Monday at 09:00.", request: "Sum up the bills that are due this week", days: [0], time: "09:00", created_at: ago(3 * 60 * MIN) },
];

// The ids match the ones the Files screen links to (lib/preview.tsx).
let tasks: TaskItem[] = [
  task("arjun", "Reply to Arjun about the rent", "waiting", ago(20 * MIN),
    [step("Plan the steps", "big", 980), step("Read the thread", "small", 620, "done", "search_email"), step("Draft a reply", "small", 540), step("Send it", "none", 0, "waiting", "send_email")],
    {
      sources: ["3 emails from Arjun", "Memory: Arjun is your landlord"],
      pending_action: {
        action_id: "act-arjun", tool_name: "send_email", editable: ["subject", "body"],
        arguments: { to: ["arjun@example.com"], subject: "Re: Rent for January", body: "Hi Arjun,\n\nRent will go out on the 1st as usual. Could someone look at the kitchen tap this week? It’s still dripping.\n\nThe December receipt is attached.\n\nThanks", files: [{ id: "file-receipt", name: "Rent receipt December.pdf", mime: "application/pdf", size: 86_000 }] },
      },
    }),
  task("nisha", "Sum up this week’s emails from Nisha", "waiting", ago(9 * 60 * MIN),
    [step("Plan the work", "big", 2140), step("Read 23 emails, keep 6", "small", 1900, "done", "search_email"), step("Write the summary", "small", 1240), step("Book the follow-up", "none", 0, "waiting", "create_calendar_event")],
    {
      sources: ["23 emails from Nisha", "Your calendar for today", "Memory: Nisha runs the vendor contracts"],
      pending_action: { action_id: "act-nisha", tool_name: "create_calendar_event", arguments: { title: "Follow-up with Nisha", start: at(1, 16), end: at(1, 16, 30), attendees: ["nisha@example.com"] }, reason: "You asked me to sum up Nisha’s emails, but this also adds a meeting and invites her." },
    }),
  task("quote", "Ask Meera for the venue quote", "watching", ago(50 * MIN),
    [step("Plan the steps", "big", 1100), step("Send the email", "none", 0, "done", "send_email"), step("Wait for Meera’s reply", "none", 0, "waiting", "wait_for_reply")],
    { sources: ["Your Gmail"], watching: { senders: ["meera@example.com"], until: at(7, 10) } }),
  task("caterer", "Ask the caterer about Friday", "waiting", ago(3 * 60 * MIN),
    [step("Plan the steps", "big", 1050), step("Send the email", "none", 0, "done", "send_email"), step("Wait for the reply", "none", 0, "waiting", "wait_for_reply")],
    { sources: ["Your Gmail"], pending_action: { action_id: "act-caterer", tool_name: "email_reply", arguments: { from: "Dev <dev@example.com>", subject: "Re: Lunch on Friday", message: "Hi,\n\nYes, Friday works. We can serve 30 people from 12:30.\n\nDev" } } }),
  task("update", "Write the monthly update for investors", "watching", ago(4 * MIN),
    [step("Plan the steps", "big", 1200), step("Find out what rivals launched", "none", 12000, "waiting", "give_to_bot"), step("Write the update", "small", 900, "pending")],
    { request: "Ask Launch Bot what rivals launched this week, then write the monthly update for investors.", sources: ["Your other bots"], helpers: [{ id: "rival", title: "What rivals launched this week", bot_id: "launch", status: "running", cost_usd: 0.0083 }] }),
  task("rival", "What rivals launched this week", "running", ago(3 * MIN),
    [step("Plan the work", "big", 1900), step("Search the web for “planner app launch this week”", "small", 3100, "done", "web_search"), step("Read news.example.com/planner-apps", "small", 4200, "done", "read_page"), step("Read blog.example.com/release-notes", "small", 4600, "running", "read_page")],
    { bot_id: "launch", source: "bot", parent_id: "update", sources: ["The web"], goal: { done_when: ["At least 3 launches from the last 7 days", "A date and a link for each one", "Signs of what people liked"], limit_inr: 6.7, stopped: null } }),
  task("rivalold", "What rivals launched last week", "done", ago(26 * 60 * MIN),
    [step("Plan the work", "big", 1900), step("Search the web for “planner app launch”", "small", 3100, "done", "web_search"), step("Read news.example.com/daybook", "small", 4200, "done", "read_page")],
    { bot_id: "launch", finished_at: ago(26 * 60 * MIN), sources: ["The web"], goal: { done_when: ["Launches with dates and links"], limit_inr: 10, stopped: null }, result: "### What’s new\n\n1. **Daybook added shared lists** on 21 December.\n   - People liked that a list can be shared without an account.\n   - Source: [Daybook news](https://news.example.com/daybook)\n\n### A post you could write\n\n- Shared lists or a group chat: which one gets the shopping done?" }),
  task("goa", "Plan the Goa trip for March", "running", ago(2 * MIN),
    [step("Plan the steps", "big", 1900), step("Compare train times", "small", 820, "running", "web_search"), step("Check your calendar", "none", 0, "pending"), step("Draft the itinerary", "small", 1450, "pending")],
    { sources: ["Train timetables for Bangalore to Goa", "Memory: you’d rather take the train"] }),
  task("electricity", "Pay the electricity bill", "waiting", ago(6 * MIN),
    [step("Plan the work", "big", 1180), step("Open the bill and pay it", "small", 2350, "waiting")],
    { sources: ["Its browser"], pending_action: { action_id: "act-electricity", tool_name: "browser_hand_over", arguments: { website: "https://power.example.in/pay", bot_says: "The bill is ₹1,840. Please pay it on this page, then hand it back." } } }),
  task("launch-brief", "Draft the launch email", "done", ago(3 * 60 * MIN),
    [step("Plan the steps", "big", 900), step("Read the brief", "small", 700), step("Write the draft", "small", 820)],
    { bot_id: "launch", result: "The draft is ready for Rahul to review.", sources: ["The launch brief"] }),
  task("dentist", "Find a dentist nearby", "failed", ago(DAY),
    [step("Plan the steps", "big", 980), step("Read clinic websites", "small", 410, "failed", "read_page"), step("Compare opening hours", "small", 360, "pending")],
    { error: "The clinic’s website didn’t load after three tries.", sources: ["Three clinic websites, one of which didn’t load"] }),
  task("bills", "Bills due this week", "done", ago(DAY + 60 * MIN),
    [step("Plan the steps", "big", 760), step("Search mail for bills", "none", 0, "done", "search_email"), step("List the due dates", "small", 380)],
    { result: "Electricity ₹1,840 due Monday.\nBroadband ₹799 due Thursday.", sources: ["Bill emails from the last 30 days"] }),
  task("laptops", "Compare three laptops under ₹80,000", "done", ago(4 * DAY),
    [step("Plan the steps", "big", 1300), step("Read three product pages", "small", 1240, "done", "read_page"), step("Write the comparison", "small", 560)],
    { result: "Best for travel: Nimbus 13, at 1.1 kg with a 13-hour battery.\nBest screen: Vector 15.\n\nSources: [Laptop reviews](https://example.com/laptops)", sources: ["Three product pages", "Two review sites"] }),
];

/** The next time it runs, on this device's clock. */
function nextRun(schedule: Skill["schedule"], paused: boolean): string | null {
  if (!schedule || paused) return null;
  const [h = 0, m = 0] = schedule.time.split(":").map(Number);
  for (let i = 0; i < 8; i++) {
    const d = new Date();
    d.setDate(d.getDate() + i);
    d.setHours(h, m, 0, 0);
    if (d.getTime() > Date.now() && schedule.days.includes((d.getDay() + 6) % 7)) return d.toISOString();
  }
  return null;
}
const skill = (id: string, name: string, instructions: string, more: Partial<Skill>): Skill => {
  const s = { id, name, instructions, bot_id: null, steps: [], schedule: null, trigger: null, paused: false, next_run_at: null, last_run_at: null, last_task_id: null, last_error: null, runs: 0, shared: false, files: [], ...more };
  return { ...s, next_run_at: nextRun(s.schedule, s.paused) };
};
let skills: Skill[] = [
  skill("sk-bills", "Bills due this week", "Find bills in my email that are due in the next 7 days. List each one with its amount and date.", { steps: ["Search mail for bills", "List the due dates"], schedule: { days: [0], time: "09:00", skip: [] }, runs: 6, last_run_at: ago(DAY + 60 * MIN), last_task_id: "bills" }),
  skill("sk-issue", "Plan my new issue", "Read the issue. Give me a short plan with the first three steps.", { bot_id: "inbox", paused: true, trigger: { kind: "linear", watch: "assigned", status: "", team: "", words: [] } }),
  skill("sk-pull", "Review new pull requests", "Read the pull request and its diff. List the bugs and risks you find, with the file and line for each.", { bot_id: "inbox", paused: true, trigger: { kind: "github", watch: "pull", repo: "acme/web", branch: "", words: [] } }),
  skill("sk-row", "Greet a new customer", "Read the new entry. Write a short welcome message I can send them.", { bot_id: "inbox", paused: true, trigger: { kind: "notion", watch: "new", url: "https://www.notion.so/acme/Customers-0123456789abcdef0123456789abcdef" } }),
  skill("sk-lead", "Check new leads", "Read the form answers that were sent. Say whether this sounds like a serious buyer, and why.", { bot_id: "inbox", paused: true, trigger: { kind: "webhook" }, has_address: true }),
  skill("sk-price", "Laptop price", "Tell me the new price and how much it fell.", { bot_id: "inbox", paused: true, trigger: { kind: "page", url: "https://shop.example.com/nimbus-13", watch: "drop", words: [], below: 65000 }, trigger_now: "₹67,990" }),
  skill("sk-orders", "Answer order emails", "Read the email. If it is an order, write a short reply that thanks them and repeats what they ordered.", { bot_id: "inbox", trigger: { kind: "email", from: ["acme.example.com"], subject: ["order"], words: [] } }),
  skill("sk-inbox", "Sum up unread email", "Read my unread email and tell me what matters, in at most 8 lines.", { bot_id: "inbox", schedule: { days: [0, 1, 2, 3, 4], time: "08:00", skip: [] }, runs: 14, last_run_at: ago(2 * DAY), last_error: "Skipped, because its bot is paused." }),
  skill("sk-launch", "Launch checklist", "Go through the launch checklist and tell me what is still open and who owns it.", { bot_id: "launch", runs: 3, last_run_at: ago(3 * DAY), shared: true, files: [{ id: "sample-checklist", name: "Launch checklist template.docx", mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" }] }),
];

let telegram: TelegramStatus = { linked: false, status: null, username: null };
let telegramOpened = false;
// One sample app. The real list comes from python/jarvis_ai/apps/catalog.py.
let github: AppStatus = {
  id: "github", name: "GitHub", configured: true, status: null, account: null, manage_url: null, manage_label: "Choose repositories",
  about: "Review pull requests and keep up with issues", can: ["Read code, issues and pull requests in repositories you pick", "Post reviews, comments and issues, after you say yes"],
  wont: ["Approve or merge a pull request, or change your code"], lose: "Tasks and routines that use GitHub will stop until you connect it again. Reviews and comments it posted stay.",
  rules: RULES.filter((r) => r.id.startsWith("github_")).map((r) => ({ ...r, choice: "never" })),
};
let google: GoogleStatus = { configured: true, status: "active", email: "you@example.com", calendar: true, gmail: false, gmail_send: false };
let models: ModelKeys = {
  configured: true, default: { provider: "openai", model: "Jarvis standard model" },
  keys: [{ provider: "anthropic", model: "claude-sonnet-5-6", hint: "4f2a", active: false }],
};
const MODEL_LIST: Record<string, string[]> = {
  openai: ["sample-openai-large", "sample-openai-small"], anthropic: ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"],
  gemini: ["sample-gemini-pro", "sample-gemini-flash"], openrouter: ["sample/open-model", "sample/fast-model"],
};

// Same prices and limits as python/jarvis_ai/billing/plans.py.
const PLANS: Plan[] = [
  { id: "free", name: "Free", price_inr: 0, messages: 20, searches: 3, tasks: 2, routines: 2, browser_hours: 0, file_mb: 10, space_mb: 200, pages: 20, images: 2, recording_minutes: 10, longest_recording: 10, videos: 0 },
  { id: "own_key", name: "Own key", price_inr: 199, messages: 300, searches: 20, tasks: 10, routines: 10, browser_hours: 0, file_mb: 25, space_mb: 2000, pages: 100, images: 10, recording_minutes: 60, longest_recording: 30, videos: 0 },
  { id: "pro", name: "Pro", price_inr: 499, messages: 100, searches: 20, tasks: 10, routines: 30, browser_hours: 5, file_mb: 50, space_mb: 10000, pages: 50, images: 30, recording_minutes: 120, longest_recording: 60, videos: 0 },
  { id: "max", name: "Max", price_inr: 1499, messages: 200, searches: 50, tasks: 20, routines: 50, browser_hours: 10, file_mb: 200, space_mb: 25000, pages: 100, images: 60, recording_minutes: 600, longest_recording: 120, videos: 8 },
];
let plan: Plan["id"] = "free";
let buying: Plan["id"] = "free";
let renewsAt: string | null = null;
let planCancelled = false;
const used = { messages: 14, searches: 2, tasks: 0 };

function billing(): Billing {
  const ownKeyNeeded = plan === "own_key" && !models.keys.some((k) => k.active);
  const limits = PLANS.find((p) => p.id === (ownKeyNeeded ? "free" : plan))!;
  return {
    payments: true, limits_on: true, plan, own_key_needed: ownKeyNeeded, renews_at: renewsAt, cancelled: planCancelled, payment_failed: false,
    today: {
      messages: { used: used.messages, limit: limits.messages },
      searches: { used: used.searches, limit: limits.searches },
      tasks: { used: used.tasks, limit: limits.tasks },
    },
    browser: { used: limits.browser_hours ? 48 : 0, limit: limits.browser_hours * 60 },
    images: { used: 1, limit: limits.images },
    recordings: { used: 4, limit: limits.recording_minutes },
    videos: { used: 0, limit: limits.videos },
    plans: PLANS,
  };
}
function limitReached(what: "messages" | "tasks"): string | null {
  const now = billing();
  if (now.today[what].used < now.today[what].limit) return null;
  const name = PLANS.find((p) => p.id === (now.own_key_needed ? "free" : plan))!.name;
  return `You’ve used all ${now.today[what].limit} ${what === "tasks" ? "background tasks" : what} for today on the ${name} plan. You get more after midnight, or you can change plan in Settings, Plans.`;
}

function usage(days: number): UsageSummary {
  const list: UsageDay[] = Array.from({ length: days }, (_, i) => {
    const back = days - 1 - i;
    const d = new Date();
    d.setDate(d.getDate() - back);
    const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const input = 9000 + ((back * 3701) % 11000);
    const output = 2100 + ((back * 977) % 2600);
    return { date, calls: 12 + ((back * 7) % 19), input_tokens: input, cached_tokens: Math.round(input * 0.42), output_tokens: output, cost_usd: (input + output * 4) * 0.0000012 };
  });
  const total = list.reduce((a, d) => ({
    date: "", calls: a.calls + d.calls, input_tokens: a.input_tokens + d.input_tokens, cached_tokens: a.cached_tokens + d.cached_tokens,
    output_tokens: a.output_tokens + d.output_tokens, cost_usd: a.cost_usd + d.cost_usd,
  }));
  const all = total.input_tokens + total.output_tokens;
  const by_step = ([["chat", 0.58], ["memory_capture", 0.16], ["daily_brief", 0.12], ["summary", 0.09], ["embedding", 0.05]] as const).map(
    ([step_type, share]) => ({ step_type, calls: Math.round(total.calls * share), tokens: Math.round(all * share), cost_usd: total.cost_usd * share }),
  );
  return { days: list, by_step, today: list[list.length - 1]!, total, unpriced_calls: 0 };
}

// ---------- tasks that move on their own ----------

const working = (t: TaskItem) => t.status === "queued" || t.status === "running";
const change = (id: string, f: (t: TaskItem) => TaskItem) => {
  tasks = tasks.map((t) => (t.id === id ? withTotals({ ...f(t), updated_at: ago(0) }) : t));
};
/** Finish the current step and start the next one. */
function advance(t: TaskItem): TaskItem {
  const now = t.steps.findIndex((s) => s.status === "running");
  const next = t.steps.findIndex((s, i) => i > now && s.status === "pending");
  const steps = t.steps.map((s, i) => (i === now ? { ...s, status: "done" as const, calls: s.model_tier === "none" ? 0 : 1 } : i === next ? { ...s, status: "running" as const } : s));
  if (next >= 0) return { ...t, status: "running", steps };
  return { ...t, status: "done", steps, finished_at: ago(0), result: t.result ?? "All done. This is a sample result, so nothing real was looked up or changed." };
}
setInterval(() => tasks.filter(working).forEach((t) => change(t.id, advance)), 4000);

// ---------- chat ----------

type Reply = { text: string; pending?: PendingAction };
const asked = new Map<string, PendingAction>();
const ask = (tool_name: string, args: Record<string, unknown>): PendingAction => {
  const action = { action_id: newId("act"), tool_call_id: newId("call"), tool_name, arguments: args };
  asked.set(action.action_id, action);
  return action;
};

type NewBot = Partial<Omit<Bot, "rules">> & { rules: Record<string, BotRule["choice"]>; routines: (Pick<Skill, "name" | "instructions" | "schedule"> & Partial<Pick<Skill, "trigger">>)[] };
function makeBot({ rules, routines, ...fields }: NewBot): Bot {
  const made = { is_main: false, paused: false, spent_today_inr: 0, unpriced_calls: 0, ...fields, rules: withRules(RULES, rules), id: newId("bot") } as Bot;
  bots = [...bots, made];
  skills = [...skills, ...routines.map((r) => ({ ...skill(newId("skill"), r.name, r.instructions, { schedule: r.schedule, trigger: r.trigger ?? null, bot_id: made.id }), paused: !!(r.schedule || r.trigger), next_run_at: null }))];
  return made;
}
function newsBot(): PendingAction {
  const job = "You follow AI news for the user. Always say where a story comes from.";
  const instructions = "Find the 5 AI stories from the last 24 hours that matter most. For each, say what happened in at most 30 words and link the source.";
  const plan: NewBot = {
    name: "AI News", job, color: "#6a4ce2", daily_limit_inr: 50, run_limit_inr: 10,
    rules: { send_email: "never", read_email: "never", add_events: "never", read_calendar: "never", browser: "never", browser_submit: "never", github_read: "never", github_review: "never", github_issues: "never" },
    routines: [{ name: "Morning news", instructions, schedule: { days: [0, 1, 2, 3, 4, 5, 6], time: "08:00", skip: [] } }],
  };
  return ask("create_bot", {
    name: plan.name, job, "Routine “Morning news”": `Every day at 8:00 am\n${instructions}`, by_itself: "search the web and read pages", after_asking_you: "set reminders, save notes",
    never: "send emails, read your email, add calendar events, see your calendar, use its browser, send, buy or book on websites", spending_limit: "₹50 a day, ₹10 a task", plan,
  });
}

function replyTo(message: string): Reply {
  const m = message.toLowerCase();
  if (/\b(bot|agent)\b/.test(m)) return { text: "", pending: newsBot() };
  if (/\b(e-?mail|send)\b/.test(m)) return { text: "", pending: ask("send_email", { to: ["nisha@example.com"], subject: "Quick update", body: "Hi Nisha,\n\nThe contract is signed. I’ll send it over today.\n\nThanks" }) };
  if (/\b(calendar|meeting|book)\b/.test(m)) return { text: "", pending: ask("create_calendar_event", { title: "Catch-up with Nisha", start: at(1, 16), end: at(1, 16, 30) }) };
  if (/\bremind\b/.test(m)) return { text: "Done. I’ll remind you." };
  if (/\bremember\b/.test(m)) return { text: "Got it. I’ll remember that." };
  if (/\bplate\b|\btoday\?/.test(m) && !m.includes("news")) return { text: "Three things today:\n\n1. Call the bank about the card\n2. Reply to Arjun about the rent, which needs your OK\n3. The Goa plan, which I’m still working on" };
  if (/\bnews\b|\bsearch\b/.test(m)) {
    used.searches = Math.min(used.searches + 1, billing().today.searches.limit);
    return { text: "Here’s a sample of how web answers look:\n\n1. A city opens a new metro line [Sample News](https://example.com/metro)\n2. Rain expected over the weekend [Sample Weather](https://example.com/rain)\n\nMore at https://example.com/news." };
  }
  if (m.includes("18%")) return { text: "18% of 2,450 is 441." };
  return { text: "This is a sample reply, so no AI model was used. Try “send an email to Nisha” to see an approval, “news” to see links, or “show an error” to see an error." };
}

const events = (run: (send: (event: unknown) => void) => Promise<void>, signal?: AbortSignal | null): Response => {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    async start(c) {
      const stop = () => c.error(new DOMException("Aborted", "AbortError"));
      signal?.addEventListener("abort", stop);
      try {
        await run((e) => {
          if (!signal?.aborted) c.enqueue(encoder.encode(`data: ${JSON.stringify(e)}\n\n`));
        });
      } finally {
        signal?.removeEventListener("abort", stop);
        if (!signal?.aborted) c.close();
      }
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
};

const fileRef = (id: string) => { const { name = "File", mime = "" } = files.find((f) => f.id === id) ?? {}; return { id, name, mime }; };
let files: StoredFile[] = [
  { id: "file-receipt", name: "Rent receipt December.pdf", mime: "application/pdf", size: 86_000, pages: 1, created_at: ago(30 * MIN), conversation_id: null, made: false, from_email: true, version: 1 },
  { id: "file-costs", name: "Launch costs.xlsx", mime: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", size: 18_400, pages: 1, created_at: ago(5 * 60 * MIN), conversation_id: "launch-email", made: true, version: 2, bot_id: "launch" },
  { id: "file-venue", name: "Venue at night.jpg", mime: "image/jpeg", size: 2_310_000, pages: 1, created_at: ago(2 * DAY), conversation_id: "launch-email", made: false, version: 1, bot_id: "launch" },
  { id: "file-rent", name: "Rent agreement.pdf", mime: "application/pdf", size: 1_240_000, pages: 6, created_at: ago(3 * DAY), conversation_id: "launch-email", made: false, version: 1, pinned: true },
];

const lately = (days: number) => new Date(Date.now() - days * DAY).toLocaleDateString("en-CA");
const drift = (from: number, step: number, seed: number) => Array.from({ length: 30 }, (_, i) => (i === 11 && seed === 2 ? null : Math.round(from + step * i + Math.sin(i * 1.7 + seed) * from * 0.012 + Math.sin(i * 0.6 + seed) * from * 0.02)));
let reports: (Omit<Report, "bot_id"> & { bot_id: string | null })[] = [
  {
    id: "rep-shares", name: "Tech shares", bot_id: null, how: "", skill_id: null, shared: false, share_key: null, updated_at: ago(3 * 60 * MIN),
    comments: [{ id: 1, text: "Add Infosys to the chart", about: "Share price", done: true, created_at: ago(2 * DAY) }, { id: 2, text: "Say why a share moved more than 3% in a day", about: "", done: false, created_at: ago(60 * MIN) }],
    blocks: [
      { type: "numbers", items: [{ label: "TCS", value: "₹4,212", note: "Up 2.1% this month" }, { label: "Infosys", value: "₹1,894", note: "Up 0.8% this month" }, { label: "Wipro", value: "₹561", note: "Down 1.4% this month" }] },
      { type: "chart", title: "Share price", chart: "line", unit: "₹", labels: Array.from({ length: 30 }, (_, i) => lately(29 - i)), series: [{ name: "TCS", values: drift(4120, 4, 0) }, { name: "Infosys", values: drift(1870, 1, 2) }, { name: "Wipro", values: drift(570, -0.3, 4) }] },
      { type: "text", text: "TCS rose after it won a **five year contract** with a bank in Europe. Wipro fell with the wider market.\n\n- Results for the quarter come out on 10 January\n- Read more at [Market News](https://news.example.com/it-shares)" },
      { type: "heading", text: "How big they are" },
      { type: "chart", title: "Yearly sales", chart: "bar", unit: "₹", labels: ["TCS", "Infosys", "Wipro", "HCLTech"], series: [{ name: "Sales", values: [2408930000000, 1536700000000, 897600000000, 1099130000000] }] },
      { type: "chart", title: "Profit by area", chart: "bar", unit: "%", labels: ["Banking and financial services", "Retail and consumer goods", "Communication and media", "Energy and utilities"], series: [{ name: "This year", values: [24.1, 18.3, -3.2, 12] }, { name: "Last year", values: [22.8, 19, 4.1, 11.5] }] },
      { type: "table", title: "What moved them", columns: ["Day", "Share", "Change", "Why"], rows: [[lately(9), "TCS", "+3.4%", "Won a contract with a [bank](https://news.example.com/tcs)"], [lately(6), "Wipro", "-2.2%", "A big customer cut its spending"], [lately(1), "Infosys", "+1.1%", "New head of sales named"]] },
      { type: "button", label: "Check my launch", skill_id: "sk-launch", skill: "Launch checklist" },
    ],
  },
  {
    id: "rep-gold", name: "Gold price", bot_id: "launch", how: "", skill_id: "sk-launch", shared: true, share_key: "sample", updated_at: ago(26 * 60 * MIN), comments: [],
    blocks: [{ type: "chart", title: "Gold, 10 grams", chart: "line", unit: "₹", labels: Array.from({ length: 30 }, (_, i) => lately(29 - i)), series: [{ name: "Gold", values: drift(131000, 90, 1) }] }, { type: "table", title: "Price log", columns: ["Day", "Price"], rows: Array.from({ length: 30 }, (_, i) => [lately(29 - i), `₹${drift(131000, 90, 1)[i]!.toLocaleString("en-IN")}`]) }],
  },
];
const reportTask = (title: string, r: (typeof reports)[number], skillId: string | null) => {
  const made = task(newId("task"), title, "running", ago(0), [step("Plan the steps", "big", 600, "done"), step("Look up what changed", "small", 600, "running")], { request: title, sources: ["Your reports"], bot_id: r.bot_id, source: "chat", skill_id: skillId });
  tasks = [made, ...tasks];
  return json(made, 201);
};

function streamReply(message: string, conversationId: string | null, botId: string | null, fileIds: string[]): Response {
  return events(async (send) => {
    await pause(500);
    if (/show an error/i.test(message)) return send({ type: "error", error: "This is a sample error. Jarvis couldn’t answer.", status_code: 502 });
    const problem = botProblem(botId);
    if (problem) return send({ type: "error", error: problem, status_code: 409 });
    const limit = limitReached("messages");
    if (limit) return send({ type: "error", error: limit, status_code: 402 });
    used.messages += 1;
    const wants = /\b(?:make|create)\b.*\b(spreadsheet|excel|slides|presentation|word|pdf|poster|image|logo|video)\b/i.exec(message)?.[1].toLowerCase();
    const kind = wants && (/spread|excel/.test(wants) ? "xlsx" : /slides|pres/.test(wants) ? "pptx" : wants === "pdf" ? "pdf" : /poster|image|logo/.test(wants) ? "png" : wants === "video" ? "mp4" : "docx");
    const name = kind === "png" ? "Book fair poster.png" : kind === "mp4" ? "Book fair.mp4" : `Monthly budget.${kind}`;
    const made: StoredFile[] = kind ? [{ id: newId("file"), name, mime: kind === "png" ? "image/png" : kind === "mp4" ? "video/mp4" : "", size: 18_400, pages: 1, created_at: ago(0), conversation_id: conversationId, made: true, version: 1 + files.filter((f) => f.name === name).length }] : [];
    files = [...made, ...files];
    const { text, pending } = kind ? { text: kind === "png" ? "Here is your poster. Check the words on it before you print it." : kind === "mp4" ? "I’m making your video now. It takes a few minutes, and it will appear here. I’ll tell you when it’s ready." : "I made your monthly budget, with rent, food and travel, and a total for each month.", pending: null } : replyTo(message);
    for (const word of text.match(/\S+\s*/g) ?? []) {
      send({ type: "token", content: word });
      await pause(35);
    }
    let c = chats.find((x) => x.id === conversationId);
    if (!c) {
      c = { id: newId("chat"), title: message.slice(0, 60), updated_at: "", messages: [], bot: botId };
      chats = [c, ...chats];
    }
    c.updated_at = ago(0);
    c.messages.push({ id: newId("m"), role: "user", content: message, metadata: { files: files.filter((f) => fileIds.includes(f.id)) } }, { id: newId("m"), role: "assistant", content: text || "Before I do this, I need your OK.", metadata: { files: made } });
    send({ type: pending ? "confirm_required" : "done", conversation_id: c.id, pending_action: pending ?? null, files: made });
  });
}

/** In a group, the bots that are named answer, or else the first one. */
function streamGroupReplies(message: string, c: Chat, only: string): Response {
  return events(async (send) => {
    const text = message.toLowerCase();
    const members = c.group!.flatMap((id) => bots.find((b) => b.id === id) ?? []);
    const named = members.filter((b) => text.includes(b.name.toLowerCase())).sort((a, b) => text.indexOf(a.name.toLowerCase()) - text.indexOf(b.name.toLowerCase()));
    if (!only) c.messages.push({ id: newId("m"), role: "user", content: message });
    c.updated_at = ago(0);
    for (const b of only ? members.filter((m) => m.id === only) : named.length ? named : members.slice(0, 1)) {
      const who = { bot_id: b.id, bot_name: b.name };
      send({ type: "reply_start", ...who });
      await pause(700);
      const problem = botProblem(b.is_main ? null : b.id);
      if (problem) { send({ type: "reply_error", ...who, error: problem, status_code: 409 }); continue; }
      const { text: said, pending } = replyTo(message);
      if (!pending) for (const word of said.match(/\S+\s*/g) ?? []) { send({ type: "token", bot_id: b.id, content: word }); await pause(35); }
      c.messages.push({ id: newId("m"), role: "assistant", content: said || "Before I do this, I need your OK.", metadata: who });
      send({ type: "reply", ...who, pending_action: pending ?? null, files: [], reports: [] });
    }
    send({ type: "done", conversation_id: c.id });
  });
}

// Stands in for Razorpay's window: the payment simply succeeds. Set up front so the Plans screen never loads the real one.
window.Razorpay = class {
  constructor(private options: Record<string, unknown>) {}
  open() {
    const paid = this.options.handler as (p: { razorpay_payment_id: string; razorpay_signature: string }) => void;
    setTimeout(() => paid({ razorpay_payment_id: "sample", razorpay_signature: "sample" }), 600);
  }
};

// ---------- the computer ----------

const SCREEN = `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 620" font-family="sans-serif"><rect width="1000" height="620" fill="#fff"/><rect width="1000" height="70" fill="#17324d"/><text x="40" y="45" fill="#fff" font-size="26">City Power</text><text x="40" y="140" font-size="32">Pay your bill</text><text x="40" y="190" font-size="20" fill="#556">Bill for December, due Monday</text><text x="40" y="250" font-size="40">₹1,840</text><rect x="40" y="290" width="440" height="54" rx="8" fill="#f2f4f8" stroke="#c6cede"/><text x="58" y="324" font-size="18" fill="#778">Card number</text><rect x="40" y="370" width="160" height="54" rx="8" fill="#17324d"/><text x="82" y="404" font-size="20" fill="#fff">Pay now</text></svg>`)}`;
let logins = true;
let own: { url: string; at: string } | null = null;
let held = true;
type SavedItem = { id: string; host: string; last_used_at: string | null; [more: string]: unknown };
let vaultItems: SavedItem[] = [
  { id: "v1", kind: "login", name: "City Power", host: "power.example.in", url: "https://power.example.in/login", username: "asha@example.com", send: "", field: "", bots: ["main"], broken: false, last_used_at: ago(130) },
  { id: "v2", kind: "key", name: "Weather", host: "api.weather.example.com", url: "https://api.weather.example.com/v1", username: "", send: "header", field: "X-API-Key", bots: [], broken: false, last_used_at: null },
];
let browserLog = [
  { at: ago(6 * MIN), text: "Asked you to take over" },
  { at: ago(6 * MIN), text: "Pressed “Pay this bill”" },
  { at: ago(7 * MIN), text: "Filled in Customer number" },
  { at: ago(7 * MIN), text: "Opened https://power.example.in/" },
];
const note = (text: string) => void (browserLog = [{ at: ago(0), text }, ...browserLog]);
const browserTask = () => tasks.find((t) => t.sources.includes("Its browser") && (t.status === "waiting" || working(t)));

function browserStatus() {
  const t = own ? undefined : browserTask();
  return {
    set_up: true, allowed: true, used_minutes: 74, limit_minutes: 300, saved_logins: logins, log: browserLog,
    session: own || t ? { id: "s", task_id: t?.id ?? null, held: own ? true : held, ends_by: new Date(Date.now() + 14 * MIN).toISOString(), view_url: null, screen: SCREEN } : null,
    task: t ? { id: t.id, title: t.title, status: t.status, bot_id: t.bot_id, pending_action: t.pending_action } : null,
  };
}

// ---------- the pretend server ----------

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const fail = (status: number, message: string) => json({ error: { message } }, status);
const nothing = () => new Response(null, { status: 204 });

let findings = [
  { id: "f1", bot_id: "launch", task_id: "rivalold", text: "Daybook, a planner app, launched shared lists on 21 December.", url: "https://news.example.com/daybook", created_at: ago(26 * 60 * MIN) },
  { id: "f2", bot_id: "launch", task_id: "rivalold", text: "Suggested a post comparing shared lists with group chats.", url: "", created_at: ago(26 * 60 * MIN) },
];

const SAMPLE_FILES = [
  { id: "budget", name: "Home budget 2027", kind: "Google Sheet", url: "https://docs.google.com/", bots: ["main"] },
  { id: "notes", name: "Meeting notes, January", kind: "Google Doc", url: "https://docs.google.com/", bots: [] as string[] },
];
let googleFiles = { configured: true, status: "active" as "active" | null, files: SAMPLE_FILES };

/** Stands in for fetch(): answers any /api/v1 call from the sample data above. */
export async function hardcodedFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const url = new URL(input, window.location.origin);
  const method = init.method ?? "GET";
  const [area = "", id = "", action = ""] = url.pathname.replace("/api/v1/", "").split("/").map(decodeURIComponent);
  const body = init.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
  await pause(250); // long enough to see the loading states

  switch (area) {
    case "suggestions": {
      if (!id) return json(suggestions);
      const s = suggestions.find((x) => x.id === id);
      if (!s) return fail(409, "You already answered this one.");
      if (action === "dismiss") {
        suggestions = suggestions.filter((x) => (body.less ? x.topic !== s.topic : x !== s));
        return nothing();
      }
      const limit = limitReached("tasks");
      if (s.topic !== "routine" && limit) return fail(402, limit);
      suggestions = suggestions.filter((x) => x !== s);
      if (s.topic === "routine") return json({ task_id: null, skill_id: skills[0]?.id ?? null });
      used.tasks += 1;
      tasks = [task(newId("task"), s.title, "running", ago(0), [step("Plan the steps", "big", 1200, "running"), step("Do the work", "small", 900, "pending")], { sources: ["Your request"], source: "check_in", request: s.request }), ...tasks];
      return json({ task_id: tasks[0]!.id, skill_id: null });
    }
    case "shared-report": {
      const r = reports.find((x) => x.share_key && x.share_key === body.key);
      return r ? json({ name: r.name, updated_at: r.updated_at, blocks: r.blocks.filter((b) => b.type !== "button") }) : fail(404, "This link doesn’t open anything.");
    }
    case "reports": {
      if (!id) return json(reports);
      const r = reports.find((x) => x.id === id);
      if (!r) return fail(404, "That report isn’t here any more.");
      const put = (more: Partial<typeof r>) => void (reports = reports.map((x) => (x.id === id ? { ...x, ...more } : x)));
      if (action === "share") { const key = body.on ? newId("sample") : null; put({ shared: Boolean(key), share_key: key }); return json({ share_key: key }); }
      if (action === "refresh") return reportTask(`Update “${r.name}”`, r, null);
      if (action === "press") return reportTask(skills.find((s) => s.id === body.skill_id)?.name ?? "", r, String(body.skill_id));
      if (action === "comments") {
        if (method === "DELETE") { put({ comments: r.comments.filter((c) => c.id !== Number(url.pathname.split("/").pop())) }); return nothing(); }
        const c = { id: ++lastId + 100, text: String(body.text), about: String(body.about), done: false, created_at: ago(0) };
        put({ comments: [...r.comments, c] });
        return json(c, 201);
      }
      if (method === "DELETE") { reports = reports.filter((x) => x.id !== id); return nothing(); }
      return json(r);
    }
    case "files": {
      const mine = PLANS.find((p) => p.id === plan)!;
      if (method === "DELETE") { files = files.filter((f) => f.id !== id); return nothing(); }
      if (id === "spoken") { await pause(1200); return json({ text: "Remind me to call the bank tomorrow at ten." }); }
      if (action === "pin") { files = files.map((f) => (f.id === id ? { ...f, pinned: Boolean(body.pinned) } : f)); return json(files.find((f) => f.id === id)); }
      if (action === "link") {
        const file = files.find((f) => f.id === id);
        if (!file) return fail(404, "That file isn’t there any more.");
        if (file.made && file.mime === "video/mp4" && Date.now() - Date.parse(file.created_at) < 7000) return fail(409, "That file isn’t ready yet. Try again in a minute.");
        return json({ url: file.mime.startsWith("image/") ? "/icon-512.png" : file.mime === "video/mp4" ? "/sample-video.mp4" : "about:blank" });
      }
      if (action === "done") {
        const file = files.find((f) => f.id === id);
        const waiting = file && /^(audio|video)/.test(file.mime) && Date.now() - Date.parse(file.created_at) < 4000;
        if (waiting) await pause(1000);
        return json({ ...file, ready: !waiting });
      }
      if (method === "GET") return json({ on: true, recordings: true, largest: mine.file_mb * 1e6, space: mine.space_mb * 1e6, used: files.reduce((n, f) => n + f.size, 0), files });
      const file: StoredFile = { id: newId("file"), name: String(body.name), mime: String(body.mime), size: Number(body.size), pages: 1, created_at: ago(0), conversation_id: null, made: false, version: 1 };
      files = [file, ...files];
      return json({ id: file.id, upload: { url: "", headers: {} } }, 201);
    }
    case "auth":
      return json({ access_token: "sample" });
    case "me":
      if (method === "PATCH") settings = { ...settings, ...body };
      return json(settings);
    case "groups": {
      const view = (c: Chat) => ({ id: c.id, title: c.title, bot_ids: c.group!, created_at: c.updated_at, updated_at: c.updated_at });
      if (method === "GET") return json(chats.filter((c) => c.group).map(view));
      if (method === "DELETE") { chats = chats.filter((c) => c.id !== id); return nothing(); }
      const ids = body.bot_ids as string[] | undefined;
      const names = (ids ?? []).map((b) => bots.find((x) => x.id === b)?.name ?? "");
      if (ids && (ids.length < 2 || ids.length > 6)) return json({ detail: "Pick 2 to 6 bots for a group chat." }, 422);
      let c = chats.find((x) => x.id === id);
      if (!c) chats = [(c = { ...chat(newId("group"), `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`, ago(0)), group: ids }), ...chats];
      Object.assign(c, { title: String(body.name ?? "").trim() || c.title, group: ids ?? c.group });
      return json(view(c), method === "POST" ? 201 : 200);
    }
    case "conversations":
      if (id) return json(chats.find((c) => c.id === id)?.messages ?? []);
      return json(chats.filter((c) => !c.group && (c.bot ?? null) === scopeOf(url.searchParams.get("bot_id"))).map((c) => ({ id: c.id, title: c.title, created_at: c.updated_at, updated_at: c.updated_at })));
    case "chat":
      if (chats.some((c) => c.id === body.conversation_id && c.group)) return streamGroupReplies(String(body.message), chats.find((c) => c.id === body.conversation_id)!, String(body.bot_id ?? ""));
      return streamReply(String(body.message), body.conversation_id as string | null, scopeOf(body.bot_id), (body.file_ids as string[]) ?? []);
    case "actions": {
      const yes = action === "approve";
      const wanted = asked.get(id ?? "");
      if (yes && wanted?.tool_name === "create_bot") {
        const made = makeBot(wanted.arguments.plan as NewBot);
        return json({ message: `“${made.name}” is ready. Its routine is off. Open it in Bots to try it, then turn it on.`, conversation_id: "", bot_id: made.id, pending_action: null });
      }
      const owner = tasks.find((t) => t.pending_action?.action_id === id);
      if (owner) {
        const rule = RULE_FOR[owner.pending_action?.tool_name ?? ""];
        if (yes && body.always && rule) bots = bots.map((b) => ((owner.bot_id ? b.id === owner.bot_id : b.is_main) ? { ...b, rules: withRules(b.rules, { [rule]: "allow" }) } : b));
        const steps = owner.steps.map((s) => (s.status === "waiting" ? { ...s, status: yes ? ("running" as const) : ("skipped" as const) } : s));
        change(owner.id, (t) => ({ ...t, status: yes ? "running" : "cancelled", steps, pending_action: null }));
      }
      return json({ message: yes ? "Done. This is a sample, so nothing was really sent." : "Okay, I won’t do that.", conversation_id: "", pending_action: null });
    }
    case "memories": {
      if (id === "export") return json({ memories });
      if (id === "import" && action === "read") {
        await pause(900);
        const fact = (content: string, kind: string, more = {}) => ({ content, kind, private: false, known: false, like_id: "", like: "", ...more });
        return json({ left_out: 1, facts: [
          fact("The user is a product designer.", "fact"), fact("The user has a sister named Meera.", "person"), fact("The user likes short answers without bullet points.", "preference"),
          fact("The user takes medicine for asthma.", "fact", { private: true }), fact("The user wants to run a marathon in October.", "goal", { like_id: "mem-5", like: "You want to run a half marathon in March." }),
          fact("You’re vegetarian and allergic to peanuts.", "fact", { known: true }),
        ] });
      }
      if (id === "import") {
        const facts = body.facts as { content: string; kind: string; replaces: string | null }[];
        const gone = facts.map((f) => f.replaces);
        memories = [...facts.map((f) => ({ id: newId("mem"), kind: f.kind, content: f.content, source: "manual", importance: 3, confidence: 0.9, created_at: ago(0), updated_at: null, bot_id: null })), ...memories.filter((m) => !gone.includes(m.id))];
        return json({ saved: facts.length, known: 0, refused: 0 });
      }
      if (method === "DELETE") {
        const before = memories.length;
        const only = scopeOf(url.searchParams.get("bot_id"));
        memories = memories.filter((m) => (id ? m.id !== id : only !== null && m.bot_id !== only));
        return id ? nothing() : json({ deleted: before - memories.length });
      }
      if (method === "PATCH") {
        memories = memories.map((m) => (m.id === id ? { ...m, content: String(body.content), updated_at: ago(0) } : m));
        return json(memories.find((m) => m.id === id));
      }
      const kind = url.searchParams.get("kind");
      const q = (url.searchParams.get("q") ?? "").toLowerCase();
      const bot = scopeOf(url.searchParams.get("bot_id"));
      return json(memories.filter((m) => m.bot_id === bot && (!kind || m.kind === kind) && m.content.toLowerCase().includes(q)));
    }
    case "findings": {
      if (method === "DELETE") {
        findings = findings.filter((f) => f.id !== id);
        return nothing();
      }
      const bot = scopeOf(url.searchParams.get("bot_id"));
      return json({
        reports: tasks.filter((t) => t.goal && t.status === "done" && t.bot_id === bot).map((t) => ({ task_id: t.id, title: t.title, finished_at: t.finished_at, routine: t.source === "routine" })),
        findings: findings.filter((f) => f.bot_id === bot),
      });
    }
    case "channels":
      if (action === "link") {
        telegramOpened = true;
        return json({ url: "https://t.me/", expires_at: ahead(10 * MIN) });
      }
      if (method === "DELETE") {
        telegram = { linked: false, status: null, username: null };
        telegramOpened = false;
        return nothing();
      }
      if (telegramOpened) telegram = { linked: true, status: "active", username: "sample_user" };
      return json(telegram);
    case "connections":
      if (id === "apps") {
        const step = url.pathname.split("/").pop();
        if (step === "start") return json({ url: "/apps/github?code=sample&state=sample" });
        if (step === "finish") return json((github = { ...github, status: "active", account: "octocat", manage_url: "https://github.com/settings/installations" }));
        if (method === "DELETE") {
          github = { ...github, status: null, account: null, manage_url: null };
          return json({ revoked: true });
        }
        return json([github]);
      }
      if (id === "google-files") {
        if (action === "start") return json({ url: "/apps/google-files?code=sample&state=files&picked_file_ids=budget" });
        if (method === "PATCH") googleFiles = { ...googleFiles, files: googleFiles.files.map((f) => (f.id === action ? { ...f, bots: body.bots as string[] } : f)) };
        else if (method === "DELETE") googleFiles = action ? { ...googleFiles, files: googleFiles.files.filter((f) => f.id !== action) } : { configured: true, status: null, files: [] };
        else if (action === "finish") googleFiles = { configured: true, status: "active", files: SAMPLE_FILES };
        return json(googleFiles);
      }
      // Straight back to our own callback screen, as if you had said yes on Google's page.
      if (action === "start") return json({ url: `/apps/google?code=sample&state=${String(body.service)}` });
      if (action === "finish") google = { ...google, status: "active", email: "you@example.com", calendar: true, gmail: google.gmail || body.state === "gmail", gmail_send: google.gmail_send || body.state === "gmail" };
      if (method === "DELETE") {
        google = { ...google, status: null, email: null, calendar: false, gmail: false, gmail_send: false };
        return json({ revoked: true });
      }
      return json(google);
    case "model-keys":
      if (id === "models") return json({ models: MODEL_LIST[String(body.provider)] ?? [] });
      if (id === "active") models = { ...models, keys: models.keys.map((k) => ({ ...k, active: k.provider === body.provider })) };
      else if (method === "DELETE") models = { ...models, keys: models.keys.filter((k) => k.provider !== id) };
      else if (method === "PUT") {
        const provider = id as ModelKeys["keys"][number]["provider"];
        const hint = body.key ? String(body.key).slice(-4) : (models.keys.find((k) => k.provider === id)?.hint ?? "");
        models = { ...models, keys: [...models.keys.filter((k) => k.provider !== id).map((k) => ({ ...k, active: false })), { provider, model: String(body.model), hint, active: true }] };
      }
      return json(models);
    case "billing":
      if (id === "checkout") {
        buying = body.plan as Plan["id"];
        return json({ key_id: "sample", subscription_id: "sample", name: PLANS.find((p) => p.id === buying)!.name });
      }
      if (id === "confirm") {
        plan = buying;
        planCancelled = false;
        renewsAt = ahead(30 * DAY);
      }
      if (id === "cancel") planCancelled = true;
      return json(billing());
    case "bots": {
      if (id === "templates" && !action) return json(TEMPLATES.map(({ needs: _, ...t }) => t));
      if (id === "templates") {
        const t = TEMPLATES.find((x) => x.id === action)!;
        const answers = (body.answers ?? []) as string[];
        const on = Object.fromEntries(RULES.filter((r) => /^(send_email|read_email|web|github_|add_events|read_calendar|browser)/.test(r.id) && !t.needs.includes(r.id)).map((r) => [r.id, "never" as const]));
        return json({
          name: t.name, job: [`${t.about}.`, ...answers.filter(Boolean)].join(" "), daily_limit_inr: 50, run_limit_inr: 10, rules: withRules(RULES, on),
          routines: [{ name: "Every Monday", instructions: `${t.about}.`, schedule: { days: [0], time: "09:00", skip: [] }, trigger: null, holidays: "" }],
          limits: [], setup: t.questions.filter((_, i) => !answers[i]).map((q) => `You skipped a question. Put your answer in the job below: ${q.text}`),
        });
      }
      if (method === "GET") return json(bots);
      if (id === "draft") {
        await pause(900);
        const said = String(body.description ?? "");
        const answers = (body.answers ?? []) as { question: string; answer: string }[];
        if (said.length < 25 && !answers.length) return json({ questions: ["What should it do for you?", "What does your company do?"], cannot: "", instead: "", bot: null });
        return json({
          questions: [], cannot: "", instead: "",
          bot: {
            name: "Market Brief", job: "You follow the Indian stock market for the user. Always say where a fact comes from.", daily_limit_inr: 50, run_limit_inr: 10,
            rules: withRules(RULES, { send_email: "never", read_email: "never", add_events: "never", read_calendar: "never", browser: "never", browser_submit: "never", github_read: "never", github_review: "never", github_issues: "never" }),
            routines: [{ name: "Morning brief", instructions: "Find the 5 things that matter most for the Indian stock market today. For each, say what happened, why it matters, and link the source.", schedule: { days: [0, 1, 2, 3, 4], time: "09:30", skip: [] }, holidays: "NSE stock market" }],
            limits: ["It reports once a day, so it can’t warn you about sudden moves during the day."],
            setup: answers.filter((a) => !a.answer).map((a) => `You skipped this, so add it to the job below if it matters: ${a.question}`),
          },
        });
      }
      if (id === "build") {
        return json(makeBot(body as unknown as NewBot), 201);
      }
      if (method === "DELETE") {
        bots = bots.filter((b) => b.id !== id);
        chats = chats.filter((c) => c.bot !== id).map((c) => (c.group ? { ...c, group: c.group.filter((b) => b !== id) } : c));
        tasks = tasks.filter((t) => t.bot_id !== id);
        memories = memories.filter((m) => m.bot_id !== id);
        skills = skills.filter((s) => s.bot_id !== id || s.shared).map((s) => (s.bot_id === id ? { ...s, bot_id: null, schedule: null, trigger: null, paused: false, next_run_at: null } : s));
        return nothing();
      }
      bots = bots.map((b) => (b.id === id ? { ...b, ...body, rules: withRules(b.rules, (body.rules ?? {}) as Record<string, BotRule["choice"]>) } : b));
      return json(bots.find((b) => b.id === id));
    }
    case "skills": {
      if (!id && method === "GET") return json(skills);
      if (id === "days-off") return json({ days: ["2027-01-26 Republic Day", "2027-03-26 Good Friday"], url: "https://exchange.example.com/holidays" });
      const old = skills.find((s) => s.id === id);
      if (id && !old) return fail(404, "That skill doesn’t exist any more.");
      if (method === "DELETE") {
        skills = skills.filter((s) => s.id !== id);
        return nothing();
      }
      if (old && action === "improve") {
        await pause(900);
        const wish = String(body.feedback).trim().replace(/[.!?]+$/, "");
        return json({ instructions: `${old.instructions} Also: ${wish}.`, steps: old.steps, note: "" });
      }
      if (old && action === "address") {
        skills = skills.map((s) => (s.id === id ? { ...s, has_address: true } : s));
        return json({ path: `/api/v1/hooks/${newId("sample")}-${"x".repeat(24)}` }, 201);
      }
      if (old && action === "run") {
        const problem = botProblem(old.bot_id);
        if (problem) return fail(409, problem);
        const limit = limitReached("tasks");
        if (limit) return fail(402, limit);
        used.tasks += 1;
        const names = old.steps.length ? old.steps : ["Plan the steps", "Do the work"];
        const made = task(newId("task"), old.name, "running", ago(0), names.map((n, i) => step(n, i || old.steps.length ? "small" : "big", 600, i ? "pending" : "running")),
          { request: old.instructions, sources: ["Your skill"], bot_id: old.bot_id, source: (old.schedule || old.trigger) && old.paused ? "try" : "skill", skill_id: old.id,
            input: old.trigger?.kind === "github" ? "Pull request: #12 Fix login on phones\nOpened by: asha\nBranch: fix-login into main\nDescription: The button was hidden behind the keyboard." : old.trigger?.kind === "linear" ? "identifier: WEB-12\ntitle: Login fails on phones\nstatus: Todo\npriority: High" : old.trigger?.kind === "notion" ? "Page: Asha Rao\nCompany: Rao Offices\nPlan: Pro" : old.trigger?.kind === "webhook" ? "{\n \"name\": \"Asha Rao\",\n \"quantity\": 40\n}" : old.trigger?.kind === "page" ? "Page: Nimbus 13 laptop\nThe price now: ₹64,990. It was ₹67,990 before." : old.trigger && "From: Asha <asha@acme.example.com>\nSubject: New order\n\nHi, please send two oak chairs to our Pune office.\n\nThanks,\nAsha" });
        tasks = [made, ...tasks];
        skills = skills.map((s) => (s.id === id ? { ...s, runs: s.runs + 1, last_run_at: ago(0), last_task_id: made.id, last_error: null } : s));
        return json(made, 201);
      }
      const next = { ...(old ?? skill(newId("skill"), "", "", {})), ...body, ...(body.bot_id !== undefined && { bot_id: scopeOf(body.bot_id) }), ...(body.files !== undefined && { files: (body.files as string[]).map((i) => old?.files.find((f) => f.id === i) ?? fileRef(i)) }) } as Skill;
      if (skills.some((s) => s.id !== next.id && s.bot_id === next.bot_id && s.name.toLowerCase() === next.name.toLowerCase())) return fail(409, `This bot already has a skill called “${next.name}”.`);
      const isOn = (s: Skill) => !!(s.schedule || s.trigger) && !s.paused;
      const room = billing();
      const allowed = PLANS.find((p) => p.id === (room.own_key_needed ? "free" : plan))!;
      if (isOn(next) && !(old && isOn(old)) && skills.filter((s) => s.id !== next.id && isOn(s)).length >= allowed.routines) {
        return fail(402, `The ${allowed.name} plan runs up to ${allowed.routines} routines at a time. Pause one, or change plan in Settings, Plans.`);
      }
      if (!next.schedule && !next.trigger) next.paused = false;
      if (next.trigger?.kind !== "webhook") next.has_address = false;
      next.next_run_at = nextRun(next.schedule, next.paused);
      skills = old ? skills.map((s) => (s.id === id ? next : s)) : [...skills, next];
      return json(next, old ? 200 : 201);
    }
    case "notifications":
      return json(notifications);
    case "reminders":
      return json(reminders);
    case "usage":
      return json(usage(Number(url.searchParams.get("days")) || 14));
    case "vault": {
      const saved = (one: Record<string, unknown>) => ({ id: crypto.randomUUID(), kind: "login", send: "", field: "", bots: [], broken: false, last_used_at: null, ...one, host: String(one.url).replace(/^https?:\/\/(www\.)?/, "").split("/")[0]! });
      const fromForm = () => { const { secret: _, address, ...rest } = body; return saved({ ...rest, url: address }); };
      if (id === "delete") vaultItems = vaultItems.filter((i) => !(body.ids as string[]).includes(i.id));
      else if (id === "import") {
        const logins = (JSON.parse(String(body.logins)) as Record<string, unknown>[]).map(({ password: _, ...l }) => saved({ ...l, bots: body.bots }));
        vaultItems = [...vaultItems, ...logins];
        return json({ set_up: true, items: vaultItems, added: logins.length, updated: 0, skipped: 0 });
      } else if (method === "PUT") vaultItems = vaultItems.map((i) => (i.id === id ? { ...fromForm(), id: i.id, last_used_at: i.last_used_at } : i));
      else if (method === "POST") vaultItems = [...vaultItems, fromForm()];
      return json({ set_up: true, items: vaultItems });
    }
    case "browser": {
      if (method === "GET") return json(browserStatus());
      if (id === "logins") logins = false;
      if (id === "logins") return nothing();
      if (id === "open") {
        own = { url: String(body.url), at: ago(0) };
        browserLog = [{ at: ago(0), text: `Opened ${String(body.url)}` }];
        logins = true;
      } else if (own) own = null;
      else {
        held = Boolean(body.held);
        note(held ? "You took control" : "You handed it back");
        const t = browserTask();
        if (!held && t?.pending_action?.tool_name === "browser_hand_over") {
          change(t.id, (x) => ({ ...x, status: "running", pending_action: null, steps: x.steps.map((s) => (s.status === "waiting" ? { ...s, status: "running" as const } : s)) }));
        }
      }
      return json(browserStatus());
    }
    case "tasks": {
      if (!id && method === "POST") {
        const problem = botProblem(scopeOf(body.bot_id));
        if (problem) return fail(409, problem);
        const limit = limitReached("tasks");
        if (limit) return fail(402, limit);
        used.tasks += 1;
        const made = task(newId("task"), String(body.request), "running", ago(0),
          [step("Plan the steps", "big", 1200, "running"), step("Do the work", "small", 900, "pending"), step("Write it up", "small", 600, "pending")], { sources: ["Your request"], bot_id: scopeOf(body.bot_id) });
        tasks = [made, ...tasks];
        return json(made, 201);
      }
      if (!id) {
        const status = url.searchParams.get("status");
        return json(tasks.filter((t) => !status || t.status === status));
      }
      const found = tasks.find((t) => t.id === id);
      if (!found) return fail(404, "That task doesn’t exist any more.");
      if (action === "stream") {
        return events(async (send) => {
          for (;;) {
            const now = tasks.find((t) => t.id === id);
            if (!now || init.signal?.aborted) return;
            send({ type: "task", task: now });
            if (!working(now)) return;
            await pause(700);
          }
        }, init.signal);
      }
      if (action === "pin") tasks = tasks.map((t) => (t.id === id ? { ...t, pinned: Boolean(body.pinned) } : t));
      if (action === "notes") change(id, (t) => ({ ...t, notes: [...(t.notes ?? []), { text: String(body.text), at: ago(0), read: false }] }));
      if (action === "cancel") change(id, (t) => ({ ...t, status: "cancelled", pending_action: null, watching: null, steps: t.steps.map((s) => (s.status === "done" ? s : { ...s, status: "skipped" })) }));
      if (action === "retry") {
        const from = found.steps.findIndex((s) => s.status !== "done");
        change(id, (t) => ({ ...t, status: "running", error: null, finished_at: null, steps: t.steps.map((s, i) => (i < from ? s : { ...s, status: i === from ? "running" : "pending" })) }));
      }
      return json(tasks.find((t) => t.id === id));
    }
    default:
      return fail(404, `There’s no sample data for ${url.pathname} yet.`);
  }
}
