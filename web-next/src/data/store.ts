// Everything the screens show, and everything they can do. Screens use useStore(), useNeed() and the functions here;
// only this file talks to the gateway. Sample data (VITE_SHOW_HARDCODED_UI=true) comes through the same calls.
import { useEffect, useSyncExternalStore } from "react";
import { toast } from "sonner";
import * as api from "@/lib/api";
import { onAuthChange, savedEmail } from "@/lib/auth";
import { RATE } from "@/lib/format";
import { OWN_APPS } from "./constants";
import type { Bot, Chat, Connection, Memory, Message, PendingAction, Provider, Resource, Routine, RuleChoice, Settings, State, Task } from "./types";

/** The main bot's id in this app. The server files its things under no bot at all. */
export const MAIN = "jarvis";
const viewBot = (id: string | null) => id ?? MAIN;
const apiBot = (id: string) => (id === MAIN ? "" : id);

const SEEN = "jarvis_notices_seen";
const SHORTCUTS = "jarvis_shortcuts_off";
const DEFAULT_BUDGET_INR = 50;

const blank = (): State => ({
  loads: {}, flags: {}, bots: [], tasks: [], routines: [], chats: [], memories: [], findings: {}, reminders: [], suggestions: [], notices: [], notices_seen: localStorage.getItem(SEEN) ?? "",
  connections: [], models: { configured: false, default: { provider: "", model: "" }, keys: [] }, billing: null, usage: null, browser: null, library: null, reports: [], vault: null,
  settings: {
    name: "", email: savedEmail(), timezone: api.browserTimezone(), preferred_channel: "web", brief_enabled: false, brief_time: "08:00",
    brief_sections: { reminders: true, calendar: true, email: true, weather: false }, check_ins: true, quiet_enabled: false, quiet_start: "23:00", quiet_end: "07:00",
    daily_budget_inr: DEFAULT_BUDGET_INR, shortcuts: localStorage.getItem(SHORTCUTS) !== "1",
  },
});

let state = blank();
const listeners = new Set<() => void>();
const subscribe = (f: () => void) => { listeners.add(f); return () => void listeners.delete(f); };
export const getState = () => state;
function setState(change: Partial<State> | ((s: State) => Partial<State>)) {
  state = { ...state, ...(typeof change === "function" ? change(state) : change) };
  listeners.forEach((f) => f());
}
/** Pick one slice, such as (s) => s.tasks. Derive anything else with useMemo. */
export const useStore = <T>(pick: (s: State) => T): T => useSyncExternalStore(subscribe, () => pick(state));

// ---------- turning answers into what screens show ----------

const toBot = (b: api.Bot): Bot => ({ ...b, id: b.is_main ? MAIN : b.id });
const toRoutine = (s: api.Skill): Routine => ({ ...s, shared: s.shared ?? false, files: s.files ?? [], bot_id: viewBot(s.bot_id) });
const toMemory = (m: api.MemoryItem): Memory => ({ ...m, bot_id: viewBot(m.bot_id) });
export function toTask(t: api.TaskItem): Task {
  return {
    ...t, bot_id: viewBot(t.bot_id), routine_id: t.skill_id, scheduled: t.source === "routine" || t.source === "trigger", cost_inr: (t.cost_usd ?? 0) * RATE,
    helpers: (t.helpers ?? []).map((h) => ({ id: h.id, title: h.title, status: h.status, bot_id: viewBot(h.bot_id), cost_inr: (h.cost_usd ?? 0) * RATE })),
    // Planning isn't a step anyone asked for; its cost still counts in the total.
    steps: t.steps.filter((s) => s.model_tier !== "big").map((s) => ({ id: s.id, name: s.name, status: s.status, cost_inr: (s.cost_usd ?? 0) * RATE })),
  };
}
function toSettings(s: api.UserSettings): Partial<State> {
  const flags = s.feature_flags ?? {};
  const old = state.settings;
  return {
    flags,
    settings: {
      ...old, name: typeof flags.display_name === "string" ? flags.display_name : "", timezone: s.timezone, preferred_channel: s.preferred_channel,
      brief_enabled: s.brief_enabled, brief_time: s.brief_time_local.slice(0, 5), brief_sections: s.brief_sections,
      check_ins: flags.check_ins !== false, quiet_enabled: Boolean(s.quiet_hours_start && s.quiet_hours_end), quiet_start: s.quiet_hours_start?.slice(0, 5) ?? old.quiet_start, quiet_end: s.quiet_hours_end?.slice(0, 5) ?? old.quiet_end,
      daily_budget_inr: Number(flags.daily_budget_inr) || DEFAULT_BUDGET_INR,
    },
  };
}
const LINKS: Record<string, string> = { reminder: "/home", brief: "/home", daily_brief: "/home", memory: "/memory", check_in: "/home", video: "/files?type=videos" };
const toNotice = (n: api.NotificationItem) => ({
  id: n.id, kind: n.kind, body: n.body || "Open Jarvis to see this.", at: n.sent_at ?? n.created_at,
  link: LINKS[n.kind] ?? (n.ref_id && state.tasks.some((t) => t.id === n.ref_id) ? `/tasks/${n.ref_id}` : n.kind === "approval" ? "/tasks?show=waiting" : n.kind === "routine" ? "/routines" : "/tasks"),
});
function connections(g: api.GoogleStatus, t: (api.TelegramStatus & { available: boolean }), apps: api.AppStatus[]): Connection[] {
  const expired = g.status === "expired";
  const google = { account: g.email, expired, available: g.configured };
  return [
    { ...google, ...OWN_APPS.calendar, id: "calendar", owner: "Google", connected: g.calendar && g.status !== null },
    { ...google, ...OWN_APPS.gmail, id: "gmail", owner: "Google", connected: g.gmail && g.status !== null, read_only: g.gmail && !g.gmail_send },
    { ...OWN_APPS.telegram, id: "telegram", owner: "Telegram", connected: t.linked, account: t.username ? `@${t.username}` : null, expired: false, available: t.available },
    ...apps.map((a) => ({ ...a, owner: a.name, connected: a.status !== null, expired: a.status === "expired", available: a.configured })),
  ];
}
/** The question left open at the end of a chat, so it can still be answered after a reload. */
function openQuestion(m: api.ChatMessage): PendingAction | null {
  const call = m.metadata?.tool_calls?.[0];
  if (!call?.function?.name) return null;
  try {
    const args = JSON.parse(call.function.arguments || "{}") as Record<string, unknown>;
    return api.withActionId({ action_id: null, tool_call_id: call.id ?? "", tool_name: call.function.name, arguments: args, words: m.metadata?.words, editable: m.metadata?.editable, reason: m.metadata?.reason }, m.content) as PendingAction | null;
  } catch {
    return null;
  }
}
/** Groups name the main bot by its own id. */
const groupBot = (id: string) => (id === mainId ? MAIN : id);
const toGroup = (g: api.Group): Chat => ({ id: g.id, title: g.title, bot_id: "", group: g.bot_ids.map(groupBot), updated_at: g.updated_at, messages: null });
export const NEEDS_OK = "Before I do this, I need your OK.";
const isAsk = (text: string) => /action `[^`]+`/i.test(text);
const toMessages = (rows: api.ChatMessage[]): Message[] =>
  rows.map((m, i) => {
    const asks = m.role === "assistant" && isAsk(m.content);
    const pending = asks && (m.metadata?.open ?? i === rows.length - 1) ? openQuestion(m) : null;
    return { id: m.id, role: m.role === "user" ? "user" : "assistant", content: asks ? NEEDS_OK : m.content, at: m.created_at ?? "", ...(pending ? { pending } : {}), ...(m.metadata?.files ? { files: m.metadata.files } : {}), ...(m.metadata?.reports ? { reports: m.metadata.reports } : {}), ...(m.metadata?.bot_id ? { by: { id: groupBot(m.metadata.bot_id), name: m.metadata.bot_name ?? "A bot" } } : {}) };
  });

// ---------- loading ----------

/** Things hidden while their Undo is still on screen, so a refresh doesn't bring them back early. */
const leaving = new Set<string>();
const staying = <T extends { id: string }>(list: T[]) => (leaving.size ? list.filter((x) => !leaving.has(x.id)) : list);

/** Ask something for every bot, a few at a time. */
async function everyBot<T>(ask: (botId: string) => Promise<T[]>): Promise<T[]> {
  if (!state.loads.bots?.ready) await refresh("bots");
  if (!state.bots.length) throw new Error(state.loads.bots?.error || "Couldn’t load your bots.");
  const out: T[] = [];
  for (let i = 0; i < state.bots.length; i += 4) out.push(...(await Promise.all(state.bots.slice(i, i + 4).map((b) => ask(b.id)))).flat());
  return out;
}

const LOADERS: Record<Resource, () => Promise<Partial<State> | (() => Partial<State>)>> = {
  settings: async () => { const s = await api.fetchSettings(); return () => toSettings(s); },
  bots: async () => {
    const bots = await api.fetchBots();
    mainId = bots.find((b) => b.is_main)?.id ?? "";
    return { bots: bots.map(toBot) };
  },
  tasks: async () => { const t = (await api.fetchTasks()).map(toTask); return () => ({ tasks: withOlder(t) }); },
  routines: async () => { const r = (await api.fetchSkills()).map(toRoutine); return () => ({ routines: staying(r) }); },
  chats: async () => {
    const chats = await everyBot(async (id) => (await api.fetchConversations(apiBot(id))).map((c): Chat => ({ id: c.id, title: c.title, bot_id: id, updated_at: c.updatedAt, messages: null })));
    // A server from before group chats, or one without a database, has none.
    const groups = await api.fetchGroups().catch((e: unknown) => { if (e instanceof api.ApiError && (e.status === 404 || e.status === 503)) return []; throw e; });
    const found = [...chats, ...groups.map(toGroup)];
    return () => ({ chats: [...state.chats.filter((c) => c.id.startsWith(NEW)), ...found.map((c) => { const old = state.chats.find((x) => x.id === c.id); return { ...c, messages: old?.messages ?? null, key: old?.key }; })] });
  },
  memories: async () => { const m = await everyBot(async (id) => (await api.fetchMemories("", "", apiBot(id))).map(toMemory)); return () => ({ memories: staying(m) }); },
  reminders: async () => ({ reminders: (await api.fetchReminders()).filter((r) => !r.done).sort((a, b) => a.due_at.localeCompare(b.due_at)) }),
  suggestions: async () => { const s = await api.fetchSuggestions(); return () => ({ suggestions: s.map((x) => ({ ...x, bot_id: viewBot(x.bot_id) })) }); },
  notices: async () => {
    const n = (await api.fetchNotifications(30)).filter((x) => x.status !== "skipped" && x.status !== "deduped");
    return () => ({ notices: n.map(toNotice) });
  },
  connections: async () => {
    const off = { linked: false, status: null, username: null, available: false };
    const [g, t, apps] = await Promise.all([
      api.fetchGoogle(),
      api.fetchTelegram().then((x) => ({ ...x, available: true }), (e: unknown) => { if (e instanceof api.ApiError && e.status === 503) return off; throw e; }),
      api.fetchApps(),
    ]);
    return { connections: connections(g, t, apps) };
  },
  models: async () => ({ models: await api.fetchModelKeys() }),
  billing: async () => ({ billing: await api.fetchBilling() }),
  usage: async () => ({ usage: await api.fetchUsage(30) }),
  files: async () => { const f = await api.fetchFiles(); return { library: { ...f, files: f.files.map((x) => ({ ...x, bot_id: viewBot(x.bot_id ?? null) })) } }; },
  reports: async () => ({ reports: (await api.fetchReports()).map((r) => ({ ...r, bot_id: viewBot(r.bot_id) })) }),
  browser: async () => ({ browser: await api.fetchBrowser() }),
  vault: async () => ({ vault: toVault(await api.fetchVault()) }),
};
/** The list has the newest 200. Keep an older task someone opened from a link. */
const withOlder = (fresh: Task[]) => [...fresh, ...state.tasks.filter((t) => pinned.has(t.id) && !fresh.some((f) => f.id === t.id))];
const pinned = new Set<string>();

let session = 0; // goes up on sign-out, so late answers for the last person are dropped
const busy = new Map<Resource, Promise<void>>();
const loadedAt = new Map<Resource, number>();

/** Fetch it again. Never throws: what went wrong is in state.loads. */
export function refresh(...which: Resource[]): Promise<void> {
  return Promise.all(which.map((r) => {
    const running = busy.get(r);
    if (running) return running;
    const mine = session;
    const job = steady(LOADERS[r])
      .then((got) => { if (mine === session) { loadedAt.set(r, Date.now()); setState((s) => ({ ...(typeof got === "function" ? got() : got), loads: { ...s.loads, [r]: { ready: true, error: "" } } })); } })
      .catch((e: unknown) => { if (mine === session) setState((s) => ({ loads: { ...s.loads, [r]: { ready: s.loads[r]?.ready ?? false, error: words(e) } } })); })
      .finally(() => { if (busy.get(r) === job) busy.delete(r); });
    busy.set(r, job);
    return job;
  })).then(() => {});
}
/** An answer that was on its way while something changed may be out of date, so ask again. */
let changes = 0;
async function steady<T>(ask: () => Promise<T>): Promise<T> {
  for (let i = 0; ; i++) {
    const at = changes;
    const got = await ask();
    if (at === changes || i === 3) return got;
  }
}
const words = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong. Try again.");

onAuthChange(() => {
  if (api.getToken()) return setState((s) => ({ settings: { ...s.settings, email: savedEmail() } }));
  forgetEveryone();
});
function forgetEveryone() {
  session++;
  streams.forEach((s) => s.stop.abort());
  streams.clear();
  for (const m of [busy, loadedAt]) m.clear();
  for (const s of [leaving, pinned]) s.clear();
  setState(blank());
}
/** Start over: used by the sample-data menu and after signing out. */
export const startOver = forgetEveryone;

/** Load what a screen shows. The first time it waits; after that it shows what it has and refreshes quietly. */
export function useNeed(which: readonly Resource[]): { status: "loading" | "error" | "ready"; error: string; retry: () => void } {
  const loads = useStore((s) => s.loads);
  const key = which.join();
  const fresh = Object.keys(loads).length === 0; // true again after starting over
  useEffect(() => {
    const stale = (key ? (key.split(",") as Resource[]) : []).filter((r) => Date.now() - (loadedAt.get(r) ?? 0) > 5000);
    if (stale.length) void refresh(...stale);
  }, [key, fresh]);
  const failed = which.find((r) => loads[r] && !loads[r].ready);
  return {
    status: failed ? "error" : which.every((r) => loads[r]?.ready) ? "ready" : "loading",
    error: failed ? loads[failed]!.error : "",
    retry: () => { const again = which.filter((r) => !state.loads[r]?.ready); setState((s) => ({ loads: Object.fromEntries(Object.entries(s.loads).filter(([r]) => !again.includes(r as Resource))) })); void refresh(...again); },
  };
}

// ---------- staying up to date ----------

/** Tasks move on the server, so look often while one is working and now and then otherwise. */
export function useLiveUpdates() {
  useEffect(() => {
    let before = "";
    const look = async () => {
      await refresh("tasks");
      const now = state.tasks.map((t) => t.id + t.status).join();
      if (before && now !== before) void refresh("notices", "bots");
      before = now;
    };
    const timer = setInterval(() => {
      if (document.hidden) return;
      const age = Date.now() - (loadedAt.get("tasks") ?? 0);
      if (age > (state.tasks.some(isWorking) ? 3500 : 20_000)) void look();
      if (Date.now() - (loadedAt.get("notices") ?? 0) > 60_000) void refresh("notices");
    }, 2000);
    const back = () => { if (!document.hidden && Date.now() - (loadedAt.get("tasks") ?? 0) > 5000) void look(); };
    document.addEventListener("visibilitychange", back);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", back); };
  }, []);
}

const putTask = (t: api.TaskItem) => setState((s) => { const v = toTask(t); return { tasks: s.tasks.some((x) => x.id === v.id) ? s.tasks.map((x) => (x.id === v.id ? v : x)) : [v, ...s.tasks] }; });

/** Follow one task step by step while its page is open. */
export function useFollowTask(id: string, working: boolean) {
  useEffect(() => {
    if (!working) return;
    const stop = new AbortController();
    const mine = session;
    api.watchTask(id, (t) => mine === session && putTask(t), stop.signal).then(() => { if (!stop.signal.aborted) void refresh("bots", "notices"); }, () => {}); // the regular refresh carries on if this breaks
    return () => stop.abort();
  }, [id, working]);
}
/** A task from a link that isn't in the list. */
export async function findTask(id: string): Promise<"found" | "gone" | string> {
  try {
    const t = await api.fetchTask(id);
    pinned.add(id);
    putTask(t);
    return "found";
  } catch (e) {
    return e instanceof api.ApiError && (e.status === 404 || e.status === 422) ? "gone" : words(e);
  }
}

// ---------- making changes ----------

/** Sent to screens that can open the plans page. */
export const plansLink = { open: () => {} };

/** Says what didn't work and why, with a way out when it's the plan. */
export function sayFailed(what: string, e: unknown) {
  if (e instanceof api.UnauthorizedError) return;
  toast.error(what, { description: words(e), duration: 8000, ...(e instanceof api.PlanLimitError ? { action: { label: "See plans", onClick: () => plansLink.open() } } : {}) });
}
/** Make a change. guess shows it straight away; if the server says no, things go back and the reason is shown. */
async function change<T>(what: string, call: () => Promise<T>, guess?: () => Partial<State>): Promise<{ ok: true; value: T } | { ok: false }> {
  const mine = session;
  let before: Partial<State> = {};
  if (guess) {
    const next = guess();
    before = Object.fromEntries(Object.keys(next).map((k) => [k, state[k as keyof State]]));
    setState(next);
  }
  changes++;
  try {
    return { ok: true, value: await call() };
  } catch (e) {
    if (mine === session) setState(before);
    sayFailed(what, e);
    return { ok: false };
  } finally {
    changes++;
  }
}

export type Undo = () => void;
const UNDO_MS = 6000;
const closing = new Set<() => void>();
window.addEventListener("pagehide", () => closing.forEach((f) => f()));
/** Hide something now and delete it when Undo runs out, or when the page closes. */
function removeSoon(key: "routines" | "memories", ids: string[], call: () => Promise<unknown>, what: string): Undo {
  const gone = (state[key] as { id: string }[]).filter((x) => ids.includes(x.id));
  ids.forEach((id) => leaving.add(id));
  const show = (list: { id: string }[]) => setState({ [key]: list } as Partial<State>);
  show(staying(state[key] as { id: string }[]));
  const back = () => { ids.forEach((id) => leaving.delete(id)); show([...gone, ...(state[key] as { id: string }[]).filter((x) => !ids.includes(x.id))]); };
  const mine = session;
  const send = () => {
    clearTimeout(timer);
    closing.delete(send);
    if (mine !== session) return;
    call().then(() => ids.forEach((id) => leaving.delete(id)), (e) => { if (mine === session) back(); sayFailed(what, e); });
  };
  const timer = setTimeout(send, UNDO_MS);
  closing.add(send);
  return () => { if (!closing.delete(send)) return; clearTimeout(timer); back(); };
}
/** How long a message with Undo stays up. Matches the wait before the change is sent. */
export const UNDO_TOAST_MS = UNDO_MS - 400;

// ---------- reading ----------

export const isWorking = (t: Pick<Task, "status">) => t.status === "queued" || t.status === "running";
export const isOver = (t: Pick<Task, "status">) => t.status === "done" || t.status === "failed" || t.status === "cancelled";
const LOADING_BOT: Bot = { id: MAIN, name: "Jarvis", job: "", color: "#2038d6", is_main: true, paused: false, daily_limit_inr: null, run_limit_inr: 10, spent_today_inr: 0, unpriced_calls: 0, rules: [] };
export const botOf = (bots: Bot[], id: string) => bots.find((b) => b.id === id) ?? bots.find((b) => b.is_main) ?? LOADING_BOT;
export const overLimit = (b: Bot) => b.daily_limit_inr !== null && b.spent_today_inr >= b.daily_limit_inr;
/** The plan whose limits apply now. Without a key of your own, "Own key" gives the Free ones. */
export const planNow = (b: api.Billing | null) => b?.plans.find((p) => p.id === (b.own_key_needed ? "free" : b.plan));

// ---------- tasks ----------

export async function createTask(request: string, botId = MAIN): Promise<Task | null> {
  const r = await change("That task didn’t start", () => api.createTask(request, apiBot(botId)));
  if (!r.ok) return null;
  putTask(r.value);
  void refresh("billing");
  return toTask(r.value);
}
async function moveTask(what: string, call: () => Promise<api.TaskItem>) {
  const r = await change(what, call);
  if (r.ok) putTask(r.value);
  return r.ok;
}
export const stopTask = (id: string) => moveTask("The task didn’t stop", () => api.cancelTask(id));
export const retryTask = (id: string) => moveTask("The task didn’t start again", () => api.retryTask(id));

/** Keep a file, or what a task wrote, at the top of Files. */
export const pinFile = (id: string, pinned: boolean) => change("That wasn’t pinned", () => api.pinFile(id, pinned), () => ({ library: state.library && { ...state.library, files: state.library.files.map((f) => (f.id === id ? { ...f, pinned } : f)) } }));
export const pinTask = (id: string, pinned: boolean) => change("That wasn’t pinned", () => api.pinTask(id, pinned), () => ({ tasks: state.tasks.map((t) => (t.id === id ? { ...t, pinned } : t)) }));
export async function deleteFile(id: string): Promise<void> {
  const r = await change("That file wasn’t deleted", () => api.deleteFile(id));
  if (r.ok) await refresh("files"); // the room it took is free again
}

// ---------- live reports ----------

/** The whole report, "gone", or why it didn't load. */
export async function loadReport(id: string): Promise<api.Report | string> {
  try {
    const r = await api.fetchReport(id);
    return { ...r, bot_id: viewBot(r.bot_id) };
  } catch (e) {
    return e instanceof api.ApiError && e.status === 404 ? "gone" : words(e);
  }
}
async function startFrom(what: string, call: () => Promise<api.TaskItem>): Promise<Task | null> {
  const r = await change(what, call);
  if (!r.ok) return null;
  putTask(r.value);
  void refresh("billing");
  return toTask(r.value);
}
export const refreshReport = (id: string) => startFrom("The update didn’t start", () => api.refreshReport(id));
export const pressReportButton = (id: string, skillId: string) => startFrom("That didn’t start", () => api.pressButton(id, skillId));
export const shareReport = async (id: string, on: boolean) => (await change(on ? "It wasn’t shared" : "It’s still shared", () => api.shareReport(id, on))).ok;
export const addReportComment = async (id: string, text: string, about: string) => (await change("The comment wasn’t added", () => api.addComment(id, text, about))).ok;
export const deleteReportComment = async (id: string, comment: number) => (await change("The comment wasn’t deleted", () => api.deleteComment(id, comment))).ok;
export async function deleteReport(id: string): Promise<boolean> {
  const r = await change("The report wasn’t deleted", () => api.deleteReport(id));
  if (r.ok) setState((s) => ({ reports: s.reports.filter((x) => x.id !== id) }));
  return r.ok;
}

/** Change or add something while it runs. */
export const addNote = (id: string, text: string) => moveTask("The task wasn’t changed", () => api.addTaskNote(id, text));

/** Say yes to what Jarvis offered. Returns where to see it, or "" when it didn't start. */
export async function acceptSuggestion(id: string): Promise<string> {
  const r = await change("That didn’t start", () => api.acceptSuggestion(id));
  void refresh("suggestions", "billing");
  if (!r.ok) return "";
  if (!r.value.task_id) { void refresh("routines"); return "/routines"; }
  await findTask(r.value.task_id);
  return `/tasks/${r.value.task_id}`;
}
/** less = and nothing about this topic for a month. */
export async function dismissSuggestion(id: string, less = false): Promise<boolean> {
  const r = await change("That wasn’t dismissed", () => api.dismissSuggestion(id, less), () => ({ suggestions: state.suggestions.filter((s) => s.id !== id) }));
  return r.ok;
}

/** Say yes or no to what a task asked. always also stops this bot asking about it. */
export async function answerTask(task: Task, yes: boolean, always = false, edits: api.Edits = {}): Promise<boolean> {
  const id = task.pending_action!.action_id;
  const r = await change<unknown>(yes ? "That didn’t go through" : "The task didn’t stop", () => (yes ? api.approveAction(id, always, edits) : api.rejectAction(id)));
  if (r.ok) await findTask(task.id);
  else void refresh("tasks"); // it may have been answered on Telegram
  void refresh("bots", "notices");
  return r.ok;
}

// ---------- bots ----------

export type BotFields = api.BotFields;
let mainId = ""; // what the server calls the main bot, for changing it
const putBot = (b: api.Bot) => setState((s) => { const v = toBot(b); return { bots: s.bots.some((x) => x.id === v.id) ? s.bots.map((x) => (x.id === v.id ? v : x)) : [...s.bots, v] }; });

/** Asks for a setup to check. Nothing is saved. */
export async function draftBot(description: string, answers: { question: string; answer: string }[]): Promise<api.BotDraft | null> {
  const r = await change("The bot wasn’t set up", () => api.draftBot(description, answers));
  void refresh("billing"); // it used one message
  return r.ok ? r.value : null;
}
export async function openTemplate(id: string, answers: string[]): Promise<api.BotSetup | null> {
  const r = await change("The bot didn’t open", () => api.openTemplate(id, answers));
  return r.ok ? r.value : null;
}
/** Makes the bot with its rules and routines, all or nothing. Routines start off. */
export async function buildBot(setup: Parameters<typeof api.buildBot>[0]): Promise<Bot | null> {
  const r = await change("The bot wasn’t created", () => api.buildBot(setup));
  if (!r.ok) return null;
  putBot(r.value);
  void refresh("routines");
  return toBot(r.value);
}
export async function updateBot(id: string, patch: Partial<BotFields & { paused: boolean; rules: Record<string, RuleChoice> }>): Promise<boolean> {
  const { rules, ...rest } = patch;
  const r = await change("The change wasn’t saved", () => api.updateBot(id === MAIN ? mainId : id, patch), () => ({
    bots: state.bots.map((b) => (b.id === id ? { ...b, ...rest, rules: rules ? b.rules.map((x) => ({ ...x, choice: rules[x.id] ?? x.choice })) : b.rules } : b)),
  }));
  if (r.ok) putBot(r.value);
  return r.ok;
}
export async function deleteBot(id: string): Promise<boolean> {
  const r = await change("The bot wasn’t deleted", () => api.deleteBot(id));
  if (!r.ok) return false;
  const others = <T extends { bot_id: string }>(list: T[]) => list.filter((x) => x.bot_id !== id);
  if (state.routines.some((r) => r.bot_id === id && r.shared)) void refresh("routines"); // those stay, with the main bot
  setState((s) => ({ bots: s.bots.filter((b) => b.id !== id), tasks: others(s.tasks), routines: others(s.routines), chats: others(s.chats).map((c) => (c.group ? { ...c, group: c.group.filter((b) => b !== id) } : c)), memories: others(s.memories), reports: others(s.reports) }));
  return true;
}
export async function loadFindings(botId: string) {
  const mine = session;
  const { findings } = await api.fetchFindings(apiBot(botId));
  if (mine === session) setState((s) => ({ findings: { ...s.findings, [botId]: findings } }));
}
export const deleteFinding = async (botId: string, id: string) =>
  (await change("That wasn’t removed", () => api.deleteFinding(id), () => ({ findings: { ...state.findings, [botId]: (state.findings[botId] ?? []).filter((f) => f.id !== id) } }))).ok;

// ---------- routines ----------

export type RoutineFields = api.SkillFields & { bot_id: string };
const putRoutine = (k: api.Skill) => setState((s) => { const v = toRoutine(k); return { routines: s.routines.some((x) => x.id === v.id) ? s.routines.map((x) => (x.id === v.id ? v : x)) : [v, ...s.routines] }; });
/** Its id, or "" when it wasn't saved. A saved routine stays with its bot, so bot_id only counts for a new one. */
export async function saveRoutine({ bot_id, ...fields }: RoutineFields, id?: string): Promise<string> {
  const r = await change("The routine wasn’t saved", () => (id ? api.updateSkill(id, fields) : api.createSkill({ ...fields, bot_id: apiBot(bot_id) || null })));
  if (r.ok) putRoutine(r.value);
  return r.ok ? r.value.id : "";
}
/** Its new private address, or "". It can only be seen now. */
export async function newAddress(id: string): Promise<string> {
  const r = await change("No address was made", () => api.makeAddress(id));
  if (r.ok) setState((s) => ({ routines: s.routines.map((x) => (x.id === id ? { ...x, has_address: true } : x)) }));
  return r.ok ? r.value : "";
}
export async function pauseRoutine(id: string, paused: boolean): Promise<boolean> {
  const r = await change(paused ? "The routine wasn’t paused" : "The routine didn’t start again", () => api.updateSkill(id, { paused }), () => ({ routines: state.routines.map((x) => (x.id === id ? { ...x, paused } : x)) }));
  if (r.ok) putRoutine(r.value);
  return r.ok;
}
export const deleteRoutine = (id: string): Undo => removeSoon("routines", [id], () => api.deleteSkill(id), "The routine wasn’t deleted");
export async function runRoutine(r: Routine): Promise<Task | null> {
  const got = await change(`“${r.name}” didn’t start`, () => api.runSkill(r.id));
  if (!got.ok) return null;
  putTask(got.value);
  void refresh("routines");
  return toTask(got.value);
}

/** Better instructions, from what the user said about the last result. Nothing is saved. */
export async function improveRoutine(id: string, feedback: string): Promise<api.Improved | null> {
  const r = await change("The instructions weren’t changed", () => api.improveSkill(id, feedback));
  void refresh("billing"); // it used one message
  return r.ok ? r.value : null;
}

// ---------- chat ----------

const NEW = "new-";
let made = 0;
const newId = (kind: string) => `${kind}${Date.now().toString(36)}${++made}`;
const editChat = (id: string, f: (c: Chat) => Chat) => setState((s) => ({ chats: s.chats.map((c) => (c.id === id ? f(c) : c)) }));
const addMessage = (id: string, m: Message) => editChat(id, (c) => ({ ...c, updated_at: now(), messages: [...(c.messages ?? []), m] }));
const now = () => new Date().toISOString();

type Stream = { stop: AbortController; phase: "thinking" | "writing"; /** Whose turn it is in a group chat. */ bot?: string };
const streams = new Map<string, Stream>();
export const useAnswering = (chatId: string | undefined) => useSyncExternalStore(subscribe, () => (chatId ? streams.get(chatId)?.phase : undefined));
export const useAnsweringBot = (chatId: string | undefined) => useSyncExternalStore(subscribe, () => (chatId ? streams.get(chatId)?.bot : undefined));
export const stopAnswer = (chatId: string) => streams.get(chatId)?.stop.abort();

/** A new chat gets its real id with the first answer. Screens showing the old id move to this one. */
const moved = new Map<string, string>();
export const movedTo = (id: string | undefined) => (id ? moved.get(id) : undefined);

export async function loadMessages(chatId: string): Promise<string> {
  const mine = session;
  try {
    const rows = await api.fetchMessages(chatId);
    if (mine === session && !streams.has(chatId)) editChat(chatId, (c) => ({ ...c, messages: toMessages(rows) }));
    return "";
  } catch (e) {
    return words(e);
  }
}

/** Send a message and show the answer as it arrives. Returns the chat's id straight away. */
export function sendMessage(text: string, chatId: string | null, botId: string, files: api.FileRef[] = []): string {
  const id = chatId ?? newId(NEW);
  const mine: Message = { id: newId("m"), role: "user", content: text, at: now(), files };
  if (chatId) addMessage(id, mine);
  else setState((s) => ({ chats: [{ id, title: text.length > 60 ? `${text.slice(0, 57)}…` : text, bot_id: botId, updated_at: now(), messages: [mine] }, ...s.chats] }));
  if (state.chats.find((c) => c.id === id)?.group) void answerGroup(id, text, files);
  else void answer(id, text, botId, files);
  return id;
}
export function retryMessage(chatId: string, failedId: string) {
  const c = state.chats.find((x) => x.id === chatId);
  if (!c?.messages) return;
  const failed = c.messages.find((m) => m.id === failedId);
  const question = c.messages.slice(0, c.messages.findIndex((m) => m.id === failedId)).reverse().find((m) => m.role === "user");
  editChat(chatId, (x) => ({ ...x, messages: x.messages!.filter((m) => m.id !== failedId) }));
  if (question && c.group) void answerGroup(chatId, question.content, question.files, failed?.by?.id);
  else if (question) void answer(chatId, question.content, c.bot_id, question.files);
}

/** Several bots may answer, one after another, each in a message of its own. only = just this one, again. */
async function answerGroup(chatId: string, text: string, files: api.FileRef[] = [], only?: string) {
  const mine = session;
  const stream: Stream = { stop: new AbortController(), phase: "thinking" };
  streams.set(chatId, stream);
  setState({});
  let id = "";
  const write = (m: Partial<Message> & { content: string }) =>
    editChat(chatId, (c) => ({ ...c, updated_at: now(), messages: [...(c.messages ?? []).filter((x) => x.id !== id), { id, role: "assistant", at: now(), ...m }] }));
  try {
    await api.streamGroup(text, chatId, (r, phase) => {
      if (mine !== session) return;
      const by = { id: groupBot(r.bot.id), name: r.bot.name };
      if (phase === "thinking") id = newId("m");
      stream.phase = phase === "writing" ? "writing" : "thinking";
      stream.bot = phase === "done" ? undefined : by.id;
      if (phase === "writing") write({ content: r.text, by });
      else if (phase === "thinking") setState({});
      else if (r.error) write({ content: r.error, by, error: true, limit: r.limit });
      else {
        const pending = r.pendingAction as PendingAction | null;
        write({ content: pending ? NEEDS_OK : r.text || "I don’t have anything to add.", by, files: r.files, reports: r.reports, ...(pending ? { pending } : {}) });
      }
    }, only === MAIN ? mainId : only, stream.stop.signal, files);
  } catch (e) {
    if (mine !== session || e instanceof api.UnauthorizedError) return;
    if (!stream.stop.signal.aborted) { id = newId("m"); write({ content: words(e), error: true, limit: e instanceof api.PlanLimitError }); }
  } finally {
    streams.delete(chatId);
    if (mine === session) setState({});
  }
  changes++;
  void refresh("chats", "tasks", "bots");
}

/** Raises what the server says, so the form can show it. */
export async function saveGroup(id: string | null, name: string, bots: string[]): Promise<string> {
  const ids = bots.map((b) => (b === MAIN ? mainId : b));
  changes++;
  const g = toGroup(await (id ? api.updateGroup(id, { name, bot_ids: ids }) : api.createGroup(ids, name)));
  changes++;
  setState((s) => ({ chats: id ? s.chats.map((c) => (c.id === id ? { ...c, title: g.title, group: g.group } : c)) : [{ ...g, messages: [] }, ...s.chats] }));
  return g.id;
}
export async function deleteGroup(id: string): Promise<boolean> {
  stopAnswer(id);
  const r = await change("The group chat wasn’t deleted", () => api.deleteGroup(id));
  if (r.ok) setState((s) => ({ chats: s.chats.filter((c) => c.id !== id) }));
  return r.ok;
}

async function answer(chatId: string, text: string, botId: string, files: api.FileRef[] = []) {
  const mine = session;
  const stream: Stream = { stop: new AbortController(), phase: "thinking" };
  streams.set(chatId, stream);
  setState({});
  const id = newId("m");
  const write = (m: Partial<Message> & { content: string }) =>
    editChat(chatId, (c) => ({ ...c, updated_at: now(), messages: [...(c.messages ?? []).filter((x) => x.id !== id), { id, role: "assistant", at: now(), ...m }] }));
  let real = chatId;
  try {
    const res = await api.streamChat(text, chatId.startsWith(NEW) ? null : chatId, (t) => {
      stream.phase = "writing";
      if (mine === session && !isAsk(t)) write({ content: t });
    }, apiBot(botId), stream.stop.signal, files);
    if (mine !== session) return;
    const pending = api.withActionId(res.pendingAction, res.message) as PendingAction | null;
    write({ content: pending ? NEEDS_OK : res.message || "I don’t have anything to add.", files: res.files, reports: res.reports, ...(pending ? { pending } : {}) });
    real = res.conversationId ?? chatId;
  } catch (e) {
    if (mine !== session || e instanceof api.UnauthorizedError) return;
    if (!stream.stop.signal.aborted) write({ content: words(e), error: true, limit: e instanceof api.PlanLimitError });
  } finally {
    streams.delete(chatId);
    if (mine === session) {
      if (real !== chatId) {
        moved.set(chatId, real);
        editChat(chatId, (c) => ({ ...c, id: real, key: chatId }));
      }
      setState({});
    }
  }
  changes++;
  void refresh("chats", "tasks"); // the reply may have started a task, and the server names new chats
}

/** Say yes or no to what a bot asked in a chat. */
export async function answerInChat(chatId: string, m: Message, yes: boolean, always = false, edits: api.Edits = {}): Promise<boolean> {
  const mark = (a: Message["answer"]) => editChat(chatId, (c) => ({ ...c, messages: c.messages?.map((x) => (x.id === m.id ? { ...x, answer: a } : x)) ?? null }));
  mark(yes ? "approved" : "declined");
  const r = await change<{ message?: string; bot_id?: string | null; pending_action?: api.PendingAction | null; files?: api.FileRef[]; reports?: api.ReportRef[] }>(yes ? "That didn’t go through" : "That wasn’t cancelled", () => (yes ? api.approveAction(m.pending!.action_id, always, edits) : api.rejectAction(m.pending!.action_id)));
  if (!r.ok) {
    mark(undefined);
    return false;
  }
  const reply = r.value.message || (yes ? "Done." : "Okay, I won’t do that.");
  const next = api.withActionId(r.value.pending_action ?? null, reply) as PendingAction | null;
  addMessage(chatId, { id: newId("m"), role: "assistant", ...(m.by ? { by: m.by } : {}), content: next ? NEEDS_OK : reply, at: now(), files: r.value.files, reports: r.value.reports, ...(next ? { pending: next } : {}), ...(r.value.bot_id ? { made_bot: r.value.bot_id } : {}) });
  void refresh("bots", "tasks", "reminders", "routines");
  return true;
}

// ---------- memory and notices ----------

export async function editMemory(id: string, content: string): Promise<boolean> {
  const r = await change("The memory wasn’t saved", () => api.updateMemory(id, content));
  if (r.ok) setState((s) => ({ memories: s.memories.map((m) => (m.id === id ? toMemory(r.value) : m)) }));
  return r.ok;
}
/** The facts in what another assistant wrote. Throws with why not. */
export async function readImport(text: string) {
  try {
    return await api.readImport(text);
  } finally {
    void refresh("billing"); // it used one message
  }
}
export async function saveImport(facts: Parameters<typeof api.saveImport>[0]) {
  const r = await api.saveImport(facts);
  void refresh("memories");
  return r;
}
export const forget = (id: string): Undo => removeSoon("memories", [id], () => api.deleteMemory(id), "That wasn’t forgotten");
/** One bot's memories, or every bot's. */
export async function forgetAll(botId: string | null): Promise<number | null> {
  const r = await change("Nothing was forgotten", async () => {
    if (botId !== MAIN) return api.forgetAllMemories(botId ?? "");
    // The server can clear one other bot or everyone, but not only the main bot. So these go one at a time.
    const mine = state.memories.filter((m) => m.bot_id === MAIN);
    for (const m of mine) await api.deleteMemory(m.id);
    return mine.length;
  });
  await refresh("memories");
  return r.ok ? r.value : null;
}
export function readNotices() {
  const latest = state.notices.reduce((max, n) => (n.at > max ? n.at : max), state.notices_seen);
  localStorage.setItem(SEEN, latest);
  setState({ notices_seen: latest });
}

// ---------- apps ----------

const isGoogle = (id: string): id is api.GoogleService => id === "calendar" || id === "gmail";
/** The app signs you in on its own page, so this leaves Jarvis. */
export async function connectApp({ id, owner }: Connection): Promise<boolean> {
  api.rememberApp(owner);
  const r = await change(`${owner} didn’t open`, () => (isGoogle(id) ? api.startGoogle(id) : api.startApp(id)));
  if (r.ok) location.assign(r.value.url);
  return r.ok;
}
export async function linkTelegram(): Promise<string | null> {
  const r = await change("Telegram didn’t open", () => api.linkTelegram());
  return r.ok ? r.value.url : null;
}
export async function disconnect(id: string): Promise<{ revoked: boolean } | null> {
  const r = await change("That wasn’t disconnected", async () => (id === "telegram" ? (await api.unlinkTelegram(), { revoked: true }) : isGoogle(id) ? api.disconnectGoogle() : api.disconnectApp(id)));
  await refresh("connections", "settings");
  return r.ok ? r.value : null;
}

// ---------- settings and models ----------

let saves = 0;
/** One save at a time, so quick changes reach the server in the order they were made. */
let line: Promise<unknown> = Promise.resolve();
function inOrder<T>(send: () => Promise<T>): Promise<T> {
  const next = line.then(send, send);
  line = next;
  return next;
}
export async function updateSettings(patch: Partial<Settings>): Promise<boolean> {
  const next = { ...state.settings, ...patch };
  if ("shortcuts" in patch) {
    if (next.shortcuts) localStorage.removeItem(SHORTCUTS); else localStorage.setItem(SHORTCUTS, "1");
    setState({ settings: next });
    return true;
  }
  const body: api.UserSettingsPatch = {};
  if ("timezone" in patch) body.timezone = next.timezone;
  if ("preferred_channel" in patch) body.preferred_channel = next.preferred_channel;
  if ("brief_enabled" in patch) body.brief_enabled = next.brief_enabled;
  if ("brief_time" in patch) body.brief_time_local = next.brief_time;
  if ("brief_sections" in patch) body.brief_sections = next.brief_sections;
  if ("quiet_enabled" in patch || "quiet_start" in patch || "quiet_end" in patch) {
    body.quiet_hours_start = next.quiet_enabled ? next.quiet_start : null;
    body.quiet_hours_end = next.quiet_enabled ? next.quiet_end : null;
  }
  // The server keeps these for the web app but has no fields of its own for them.
  if ("name" in patch || "daily_budget_inr" in patch || "check_ins" in patch) body.feature_flags = { ...state.flags, display_name: next.name, daily_budget_inr: next.daily_budget_inr, check_ins: next.check_ins };
  const mine = ++saves;
  const r = await change("The change wasn’t saved", () => inOrder(() => api.updateSettings(body)), () => ({ settings: next, flags: body.feature_flags ?? state.flags }));
  if (r.ok && mine === saves) setState(toSettings(r.value)); // a newer change is already on screen otherwise
  return r.ok;
}

async function changeModels(what: string, call: () => Promise<api.ModelKeys>) {
  const r = await change(what, call);
  if (r.ok) { setState({ models: r.value }); void refresh("billing"); }
  return r.ok;
}
/** These two throw, so the form can show the reason next to the key. */
export const listModels = async (provider: Provider, key: string) => (await api.listModels(provider, key)).models;
export async function saveModelKey(provider: Provider, model: string, key: string) {
  setState({ models: await api.saveModelKey(provider, model, key) });
  void refresh("billing");
}
export const switchModel = (provider: Provider | null) => changeModels("The model wasn’t changed", () => api.switchModel(provider));
export const deleteModelKey = (provider: Provider) => changeModels("The key wasn’t removed", () => api.deleteModelKey(provider));

// ---------- plan ----------

export async function cancelPlan(): Promise<boolean> {
  const r = await change("Your plan wasn’t cancelled", () => api.cancelPlan());
  if (r.ok) setState({ billing: r.value });
  return r.ok;
}
export const setBilling = (billing: api.Billing) => setState({ billing });

// ---------- the browser ----------

async function browserCall(what: string, call: () => Promise<api.BrowserStatus>) {
  const r = await change(what, call);
  if (r.ok) setState({ browser: r.value });
  return r.ok;
}
export const openBrowser = (url: string) => browserCall("That website didn’t open", () => api.openBrowser(url));
export const takeControl = () => browserCall("You don’t have control yet", () => api.controlBrowser(true));
export async function handBack() {
  const ok = await browserCall("It wasn’t handed back", () => api.controlBrowser(false));
  void refresh("tasks");
  return ok;
}
export async function clearLogins() {
  const r = await change("You’re still signed in", () => api.clearLogins());
  await refresh("browser");
  return r.ok;
}

// ---------- saved logins and API keys ----------

const VAULT_MAIN = "main"; // the main bot's name there, see python/jarvis_ai/vault/service.py
const toVault = ({ set_up, items }: api.VaultList): api.VaultList => ({ set_up, items: items.map((i) => ({ ...i, bots: i.bots.map((b) => (b === VAULT_MAIN ? MAIN : b)) })) });
const vaultBots = (bots: string[]) => bots.map((b) => (b === MAIN ? VAULT_MAIN : b));
/** These two throw, so the form can show the reason. */
export async function saveVault(id: string | null, body: api.VaultChange) {
  setState({ vault: toVault(await api.saveVault(id, { ...body, bots: vaultBots(body.bots) })) });
}
const AT_ONCE = 300;
export async function importLogins(logins: { name: string; url: string; username: string; password: string }[], bots: string[]) {
  const sum = { added: 0, updated: 0, skipped: 0 };
  for (let i = 0; i < logins.length; i += AT_ONCE) {
    const r = await api.importVault(logins.slice(i, i + AT_ONCE).map(({ name, url, username, password }) => ({ name, url, username, password })), vaultBots(bots));
    setState({ vault: toVault(r) });
    for (const k of ["added", "updated", "skipped"] as const) sum[k] += r[k];
  }
  return sum;
}
export async function deleteVault(ids: string[]) {
  const r = await change("It wasn’t deleted", () => api.deleteVault(ids));
  if (r.ok) setState({ vault: toVault(r.value) });
  return r.ok;
}

// ---------- your data ----------

/** Everything the server will give back about you, chats included. */
export async function exportAll(): Promise<object | null> {
  const r = await change("Your data wasn’t downloaded", async () => {
    await refresh("bots", "tasks", "routines", "reminders", "chats");
    const bad = (["bots", "tasks", "routines", "reminders", "chats"] as const).find((k) => state.loads[k]?.error);
    if (bad) throw new Error(state.loads[bad]!.error);
    const chats = [];
    for (const c of state.chats) if (!c.id.startsWith(NEW)) chats.push({ ...c, messages: toMessages(await api.fetchMessages(c.id)) });
    const { memories } = await api.exportMemories();
    return { exported_at: now(), bots: state.bots, tasks: state.tasks, routines: state.routines, reminders: state.reminders, memories, chats };
  });
  return r.ok ? r.value : null;
}
