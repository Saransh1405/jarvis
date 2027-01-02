// Client for the Go gateway, the same one the live app has in web/src/lib/api.ts. Keep the two in step.
// Every call goes to /api/v1/*, which Vite proxies in dev.

/** VITE_SHOW_HARDCODED_UI=true in .env: every screen runs on sample data and nothing calls the backend. */
export const SHOW_HARDCODED_UI = import.meta.env.VITE_SHOW_HARDCODED_UI === "true";

/** Where the gateway is, such as https://api.example.com. Empty means the same address as the web app. */
const API_URL = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

// Kept apart so trying the sample UI never touches a real sign-in.
export const TOKEN_KEY = SHOW_HARDCODED_UI ? "jarvis_sample_token" : "jarvis_token";

let onSignedOut = () => {};
/** Called whenever the server no longer accepts the sign-in. */
export const whenSignedOut = (f: () => void) => void (onSignedOut = f);

export class UnauthorizedError extends Error {
  constructor() {
    super("Your sign-in has ended. Sign in again to carry on.");
    onSignedOut();
  }
}
/** The server said no. status is the HTTP code. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export type AuthMode = "signup" | "login";

export type Conversation = { id: string; title: string; updatedAt: string };
export type ChatMessage = {
  id: string; role: "user" | "assistant" | string; content: string; created_at?: string;
  metadata?: { /** Whether its question can still be answered. */ open?: boolean; /** Who said it, in a group chat. */ bot_id?: string; bot_name?: string; tool_calls?: { id?: string; function?: { name?: string; arguments?: string } }[]; words?: AskWords; editable?: string[]; reason?: string; files?: FileRef[]; reports?: ReportRef[] };
};

export type PendingAction = {
  action_id: string | null;
  tool_call_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  /** How to ask, for tools of connected apps. */
  words?: AskWords | null;
  /** The arguments whose text may be rewritten before saying yes. */
  editable?: string[];
  /** Why this is asked although the bot may do it by itself. */
  reason?: string;
};
/** Texts the user rewrote, by argument. */
export type Edits = Record<string, string>;
export type AskWords = { title: string; yes: string; no: string; done: string; declined: string };

export type StreamResult = { conversationId: string | null; message: string; pendingAction: PendingAction | null; /** What it made. */ files: FileRef[]; reports: ReportRef[] };

export type BriefSections = { reminders: boolean; calendar: boolean; email: boolean; weather: boolean };

export type UserSettings = {
  user_id: string;
  timezone: string;
  locale: string;
  preferred_channel: "web" | "telegram";
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
  brief_enabled: boolean;
  brief_time_local: string;
  brief_sections: BriefSections;
  feature_flags: Record<string, unknown>;
};
export type UserSettingsPatch = Partial<Omit<UserSettings, "user_id">>;

export type MemoryItem = {
  id: string;
  kind: string;
  content: string;
  source: string;
  importance: number;
  confidence: number;
  created_at: string;
  updated_at: string | null;
  bot_id: string | null;
};

export type TelegramStatus = { linked: boolean; status: string | null; username: string | null };

export type GoogleService = "calendar" | "gmail";
export type GoogleStatus = {
  configured: boolean;
  status: "active" | "expired" | null;
  email: string | null;
  calendar: boolean;
  gmail: boolean;
  gmail_send: boolean;
};

export type NotificationItem = {
  id: string;
  kind: string;
  channel: string;
  status: string;
  ref_id: string | null;
  error: string | null;
  body: string | null;
  created_at: string;
  sent_at: string | null;
};

export type ReminderItem = {
  id: string;
  message: string;
  due_at: string;
  timezone: string;
  status: string;
  recurring: boolean;
  done: boolean;
};

export type UsageDay = {
  date: string;
  calls: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  cost_usd: number;
};
export type UsageSummary = {
  days: UsageDay[];
  by_step: { step_type: string; calls: number; tokens: number; cost_usd: number }[];
  today: UsageDay;
  total: UsageDay;
  unpriced_calls: number;
};

// ---------- token + low-level request ----------

export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY);
export const setToken = (t: string): void => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = (): void => localStorage.removeItem(TOKEN_KEY);

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function errorMessage(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const d = data as { error?: { message?: string } | string; detail?: unknown };
  if (d.error && typeof d.error === "object" && d.error.message) return d.error.message;
  if (typeof d.error === "string") return d.error;
  if (typeof d.detail === "string") return d.detail;
  return fallback;
}

async function callApi(path: string, init?: RequestInit): Promise<Response> {
  if (SHOW_HARDCODED_UI) return (await import("./preview")).previewFetch(path, init);
  try {
    let res = await fetch(API_URL + path, init);
    // The gateway allows short bursts. A call it turned away was never carried out, so sending it again is safe.
    for (let i = 0; res.status === 429 && i < 3; i++) {
      await new Promise((r) => setTimeout(r, 700 * (i + 1)));
      res = await fetch(API_URL + path, init);
    }
    return res;
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new Error("Couldn’t reach Jarvis. Check your connection and try again.");
  }
}

async function parse(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function headers(json = false): Record<string, string> {
  const h: Record<string, string> = {};
  const t = getToken();
  if (t) h.Authorization = `Bearer ${t}`;
  if (json) h["Content-Type"] = "application/json";
  return h;
}

const RENEW_AFTER = 60 * 60 * 1000;
let triedAt = 0;
/** Swaps a sign-in over an hour old for a fresh one, so using Jarvis keeps you signed in. If it fails, the old one carries on. */
async function renewSignIn(): Promise<void> {
  const old = getToken();
  if (!old || SHOW_HARDCODED_UI || Date.now() - triedAt < RENEW_AFTER) return;
  try {
    const { iat } = JSON.parse(atob(old.split(".")[1]!.replace(/-/g, "+").replace(/_/g, "/"))) as { iat: number };
    if (Date.now() - iat * 1000 < RENEW_AFTER) return;
    triedAt = Date.now();
    const res = await callApi("/api/v1/auth/renew", { method: "POST", headers: headers(true) });
    const data = (await parse(res)) as { access_token?: string } | null;
    // Signing out or in while this ran wins.
    if (res.ok && data?.access_token && getToken() === old) setToken(data.access_token);
  } catch {
    // The next hour tries again.
  }
}

/** The user's plan has none left today. */
export class PlanLimitError extends Error {}

async function request<T>(method: string, path: string, fallback: string, body?: unknown): Promise<T> {
  const res = await callApi(path, {
    method,
    keepalive: method === "DELETE", // so a delete still goes through while the page is closing
    headers: headers(body !== undefined),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await parse(res);
  if (res.status === 401) throw new UnauthorizedError();
  if (res.status === 402) throw new PlanLimitError(errorMessage(data, fallback));
  if (!res.ok) throw new ApiError(errorMessage(data, fallback), res.status);
  void renewSignIn();
  return data as T;
}

// ---------- auth + settings ----------

export async function authRequest(mode: AuthMode, email: string, password: string): Promise<string> {
  const body: Record<string, string> = { email, password };
  if (mode === "signup") body.timezone = browserTimezone();
  const res = await callApi(mode === "signup" ? "/api/v1/auth/signup" : "/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await parse(res)) as { access_token?: string } | null;
  if (mode === "login" && res.status === 401) throw new Error("That email and password don’t match.");
  if (!res.ok) {
    throw new Error(
      errorMessage(data, mode === "login" ? "That email and password don’t match." : "Couldn’t create your account. Try again."),
    );
  }
  if (!data?.access_token) throw new Error("The server didn’t send a sign-in token.");
  return data.access_token;
}

export const fetchSettings = () => request<UserSettings>("GET", "/api/v1/me/settings", "Couldn’t load your settings.");
export const updateSettings = (patch: UserSettingsPatch) =>
  request<UserSettings>("PATCH", "/api/v1/me/settings", "Couldn’t save your settings.", patch);

// ---------- files ----------

/** What a message keeps about a file it came with. */
export type FileRef = { id: string; name: string; mime: string; /** False while a recording is still being listened to. */ ready?: boolean };
export type StoredFile = FileRef & { size: number; pages: number; created_at: string; conversation_id: string | null; /** By Jarvis, not attached. */ made: boolean; /** Jarvis opened it in an email. */ from_email?: boolean; version: number; bot_id?: string | null; /** Kept at the top of Files. */ pinned?: boolean };
/** on = this server keeps files. Sizes are in bytes; space null = no limit. */
export type FilesInfo = { on: boolean; /** Sound and video can be read too. */ recordings?: boolean; largest: number; space: number | null; used: number; files: StoredFile[] };

const OFFICE = "application/vnd.openxmlformats-officedocument.";
/** What Jarvis can read, by the ending of the name. Browsers often don't know the type of Office files, or call a CSV an old Excel file. */
const TYPE_OF: Record<string, string> = {
  pdf: "application/pdf", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif",
  docx: `${OFFICE}wordprocessingml.document`, xlsx: `${OFFICE}spreadsheetml.sheet`, pptx: `${OFFICE}presentationml.presentation`, csv: "text/csv",
};
/** Only where the server can listen. What a file really holds is checked there. */
const RECORDING_TYPE_OF: Record<string, string> = {
  mp3: "audio/mpeg", m4a: "audio/mp4", wav: "audio/wav", ogg: "audio/ogg", oga: "audio/ogg", opus: "audio/ogg", flac: "audio/flac", aac: "audio/aac",
  mp4: "video/mp4", m4v: "video/mp4", mov: "video/quicktime", webm: "video/webm",
};
const typesOf = (recordings: boolean) => (recordings ? { ...TYPE_OF, ...RECORDING_TYPE_OF } : TYPE_OF);
/** For a file picker. */
export const fileAccept = (recordings: boolean) => [...new Set(Object.values(typesOf(recordings))), ...Object.keys(typesOf(recordings)).map((e) => `.${e}`)].join(",");
/** Its type, or "" when Jarvis can't read it. */
export const fileType = (file: File, recordings: boolean) => {
  const types = typesOf(recordings);
  return Object.values(types).includes(file.type) ? file.type : types[file.name.split(".").pop()!.toLowerCase()] ?? "";
};
export const isRecording = (mime: string) => /^(audio|video)\//.test(mime);
export const canRead = (recordings: boolean) =>
  `I can read PDFs, Word, Excel, PowerPoint and CSV files, and PNG, JPEG, WebP and GIF images.${recordings ? " I can also listen to recordings, such as MP3, M4A and WAV, and watch MP4, MOV and WebM videos." : ""}`;
export const fileSize = (bytes: number) => (bytes >= 1e9 ? `${+(bytes / 1e9).toFixed(1)} GB` : bytes >= 1e6 ? `${+(bytes / 1e6).toFixed(1)} MB` : `${Math.ceil(bytes / 1e3)} KB`);

export const fetchFiles = () => request<FilesInfo>("GET", "/api/v1/files", "Couldn’t load your files.");
export const pinFile = (id: string, pinned: boolean) => request<StoredFile>("PUT", `/api/v1/files/${encodeURIComponent(id)}/pin`, "Couldn’t pin that file.", { pinned });
export const deleteFile = (id: string) => request<null>("DELETE", `/api/v1/files/${encodeURIComponent(id)}`, "Couldn’t delete that file.");

/** The file goes straight to storage, not through our server. arrived = called when it is there and a recording is being listened to. */
export async function uploadFile(file: File, mime: string, signal?: AbortSignal, arrived?: () => void): Promise<StoredFile> {
  const { id, upload } = await request<{ id: string; upload: { url: string; headers: Record<string, string> } }>(
    "POST", "/api/v1/files", "The upload didn’t start. Try again.", { name: file.name || "File", mime, size: file.size },
  );
  if (upload.url) { // the sample UI has nowhere to send it
    const sent = await fetch(upload.url, { method: "PUT", headers: upload.headers, body: file, signal }).catch(() => null);
    // Storage that refuses a file looks the same here as a lost connection, so only blame the connection when it is down.
    if (!sent?.ok) throw new Error(navigator.onLine ? "I couldn’t save that file right now. Try again in a minute." : "You’re offline. Connect and try again.");
  }
  arrived?.();
  for (;;) {
    const found = await request<StoredFile>("POST", `/api/v1/files/${encodeURIComponent(id)}/done`, "I couldn’t open that file.", {});
    if (signal?.aborted) {
      deleteFile(id).catch(() => {});
      throw new Error("Stopped");
    }
    if (found.ready !== false) return found; // a long recording takes longer than one request may
  }
}

/** What is said in a short recording. The server doesn't keep the sound. */
export async function writeDown(sound: Blob): Promise<string> {
  const url = await new Promise<string>((done, failed) => {
    const reader = new FileReader();
    reader.onload = () => done(String(reader.result));
    reader.onerror = () => failed(new Error("I couldn’t read what the microphone recorded. Try again."));
    reader.readAsDataURL(sound);
  });
  const { text } = await request<{ text: string }>("POST", "/api/v1/files/spoken", "I couldn’t write that down. Try again.", { sound: url.slice(url.indexOf(",") + 1) });
  return text.trim();
}

// ---------- live reports ----------

export type ReportRef = { id: string; name: string };
export type ChartBlock = { type: "chart"; title: string; chart: "line" | "bar"; unit: string; labels: string[]; series: { name: string; values: (number | null)[] }[] };
export type ButtonBlock = { type: "button"; label: string; skill_id: string; skill: string };
export type ReportBlock =
  | { type: "heading" | "text"; text: string }
  | { type: "numbers"; items: { label: string; value: string; note: string }[] }
  | ChartBlock
  | { type: "table"; title: string; columns: string[]; rows: string[][] }
  | ButtonBlock;
export type ReportHead = ReportRef & { bot_id: string | null; how: string; /** The skill or routine that wrote it last. */ skill_id: string | null; shared: boolean; updated_at: string };
export type ReportComment = { id: number; text: string; /** The title of a chart or table, or "" for the whole report. */ about: string; done: boolean; created_at: string };
export type Report = Omit<ReportHead, "bot_id"> & { bot_id: string; share_key: string | null; blocks: ReportBlock[]; comments: ReportComment[] };
export type SharedReport = { name: string; updated_at: string; blocks: ReportBlock[] };

const reportPath = (id: string, more = "") => `/api/v1/reports/${encodeURIComponent(id)}${more}`;
export const fetchReports = () => request<ReportHead[]>("GET", "/api/v1/reports", "Couldn’t load your reports.");
export const fetchReport = (id: string) => request<Omit<Report, "bot_id"> & { bot_id: string | null }>("GET", reportPath(id), "Couldn’t load that report.");
export const deleteReport = (id: string) => request<null>("DELETE", reportPath(id), "Couldn’t delete that report.");
export const shareReport = (id: string, on: boolean) => request<{ share_key: string | null }>("PUT", reportPath(id, "/share"), "Couldn’t change who can see it.", { on });
export const refreshReport = (id: string) => request<TaskItem>("POST", reportPath(id, "/refresh"), "Couldn’t update that report.", {});
export const pressButton = (id: string, skill_id: string) => request<TaskItem>("POST", reportPath(id, "/press"), "Couldn’t start that skill.", { skill_id });
export const addComment = (id: string, text: string, about: string) => request<ReportComment>("POST", reportPath(id, "/comments"), "Couldn’t save that comment.", { text, about });
export const deleteComment = (id: string, comment: number) => request<null>("DELETE", reportPath(id, `/comments/${comment}`), "Couldn’t delete that comment.");
/** For anyone with the link, so it never sends a sign-in. */
export async function fetchSharedReport(key: string): Promise<SharedReport> {
  const res = await callApi("/api/v1/shared-report", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) });
  const data = await parse(res);
  if (!res.ok) throw new ApiError(errorMessage(data, "Couldn’t load that report."), res.status);
  return data as SharedReport;
}

/** Opens the file for the next 10 minutes. */
export const fileLink = async (id: string) =>
  (await request<{ url: string }>("GET", `/api/v1/files/${encodeURIComponent(id)}/link`, "Couldn’t open that file.")).url;

/** Opens in a new tab. The tab comes first, because browsers block one that opens after waiting. */
export async function openFile(id: string): Promise<void> {
  const tab = window.open("", "_blank");
  try {
    const url = await fileLink(id);
    if (!tab) throw new Error("Your browser blocked the new tab. Allow pop-ups for this site and try again.");
    tab.opener = null;
    tab.location.href = url;
  } catch (e) {
    tab?.close();
    throw e;
  }
}

// ---------- conversations + chat ----------

const withBot = (path: string, botId = "") => (botId ? `${path}?bot_id=${encodeURIComponent(botId)}` : path);

/** One bot's chats. No bot = the main one. */
export async function fetchConversations(botId = ""): Promise<Conversation[]> {
  const rows = await request<{ id: string; title?: string | null; created_at: string; updated_at: string }[]>(
    "GET",
    withBot("/api/v1/conversations", botId),
    "Couldn’t load your chats.",
  );
  return (rows ?? []).map((c) => ({ id: c.id, title: c.title || "New chat", updatedAt: c.updated_at || c.created_at }));
}

export async function fetchMessages(conversationId: string): Promise<ChatMessage[]> {
  const rows = await request<ChatMessage[]>(
    "GET",
    `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages`,
    "Couldn’t load this chat.",
  );
  return (rows ?? []).filter((r) => r.role !== "tool" && r.content);
}

/** A chat with several bots. bot_ids has the main bot's own id, not an empty one. */
export type Group = { id: string; title: string; bot_ids: string[]; created_at: string; updated_at: string };
export const fetchGroups = async () => (await request<Group[]>("GET", "/api/v1/groups", "Couldn’t load your group chats.")) ?? [];
export const createGroup = (bot_ids: string[], name: string) => request<Group>("POST", "/api/v1/groups", "Couldn’t make that group chat.", { bot_ids, name });
export const updateGroup = (id: string, patch: { bot_ids?: string[]; name?: string }) => request<Group>("PATCH", `/api/v1/groups/${encodeURIComponent(id)}`, "Couldn’t change that group chat.", patch);
export const deleteGroup = (id: string) => request<null>("DELETE", `/api/v1/groups/${encodeURIComponent(id)}`, "Couldn’t delete that group chat.");

function asPending(raw: unknown): PendingAction | null {
  if (!raw || typeof raw !== "object") return null;
  const p = raw as PendingAction;
  return p.tool_name ? p : null;
}

/** The backend puts the action id in the reply text when the SSE payload leaves it out. */
export function withActionId(pending: PendingAction | null, reply: string): PendingAction | null {
  if (!pending) return null;
  if (pending.action_id) return pending;
  const m =
    reply.match(/Approve action `([^`]+)`/) ?? reply.match(/\(action `([^`]+)`\)/) ?? reply.match(/Approve action ([0-9a-f-]{36})/i);
  return m?.[1] ? { ...pending, action_id: m[1] } : null;
}

type ChatEvent = { type: string; content?: string; conversation_id?: string; error?: string; status_code?: number; pending_action?: unknown; files?: FileRef[]; reports?: ReportRef[]; bot_id?: string; bot_name?: string };

/** Sends a message and gives what the server says about it, piece by piece. */
async function* chatEvents(message: string, conversationId: string | null, botId: string, signal: AbortSignal | undefined, files: FileRef[]): AsyncGenerator<ChatEvent> {
  const res = await callApi("/api/v1/chat/stream", {
    method: "POST",
    headers: headers(true),
    body: JSON.stringify({ message, conversation_id: conversationId, bot_id: botId || null, file_ids: files.map((f) => f.id) }),
    signal,
  });
  if (res.status === 401) throw new UnauthorizedError();
  if (!res.ok) throw new Error(errorMessage(await parse(res), "Jarvis couldn’t answer. Try again."));
  if (!res.body) throw new Error("No reply came back.");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const blocks = buf.split("\n\n");
    buf = blocks.pop() ?? "";
    for (const block of blocks) {
      const line = block.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      let ev: ChatEvent;
      try {
        ev = JSON.parse(line.slice(6));
      } catch {
        continue;
      }
      if (ev.type === "error") {
        const text = ev.error ?? "Jarvis hit an error.";
        throw ev.status_code === 402 ? new PlanLimitError(text) : new Error(text);
      }
      yield ev;
    }
  }
}

export async function streamChat(
  message: string,
  conversationId: string | null,
  onText: (text: string) => void,
  botId = "",
  signal?: AbortSignal,
  files: FileRef[] = [],
): Promise<StreamResult> {
  let full = "";
  let convId = conversationId;
  let pendingAction: PendingAction | null = null;
  let made: FileRef[] = [];
  let reports: ReportRef[] = [];
  let finished = false;
  for await (const ev of chatEvents(message, conversationId, botId, signal, files)) {
    if (ev.type === "token" && ev.content) {
      full += ev.content;
      onText(full);
    } else if (ev.type === "done" || ev.type === "confirm_required") {
      finished = true;
      if (ev.conversation_id) convId = ev.conversation_id;
      pendingAction = asPending(ev.pending_action) ?? pendingAction;
      made = ev.files ?? made;
      reports = ev.reports ?? reports;
    }
  }
  if (!finished) throw new Error("The reply was cut off. Try again.");
  return { conversationId: convId, message: full, pendingAction, files: made, reports };
}

export type GroupReply = { bot: { id: string; name: string }; text: string; pendingAction: PendingAction | null; files: FileRef[]; reports: ReportRef[]; error: string; /** The plan has run out. */ limit: boolean };
/** In a group chat, bots answer one after another. onReply is called when one starts, as it writes, and when it is done.
 *  onlyBot = the one to ask again after its answer failed. */
export async function streamGroup(message: string, groupId: string, onReply: (r: GroupReply, state: "thinking" | "writing" | "done") => void, onlyBot = "", signal?: AbortSignal, files: FileRef[] = []): Promise<void> {
  let now: GroupReply = { bot: { id: "", name: "" }, text: "", pendingAction: null, files: [], reports: [], error: "", limit: false };
  let finished = false;
  for await (const ev of chatEvents(message, groupId, onlyBot, signal, files)) {
    if (ev.type === "reply_start") onReply((now = { ...now, text: "", bot: { id: ev.bot_id ?? "", name: ev.bot_name ?? "" } }), "thinking");
    else if (ev.type === "token" && ev.content) onReply((now = { ...now, text: now.text + ev.content }), "writing");
    else if (ev.type === "reply") onReply({ ...now, pendingAction: asPending(ev.pending_action), files: ev.files ?? [], reports: ev.reports ?? [] }, "done");
    else if (ev.type === "reply_error") onReply({ ...now, error: ev.error || "This bot couldn’t answer.", limit: ev.status_code === 402 }, "done");
    else if (ev.type === "done") finished = true;
  }
  if (!finished) throw new Error("The reply was cut off. Try again.");
}

/** always = also stop asking about this kind of action, for the bot that asked. */
export const approveAction = (id: string, always = false, edits: Edits = {}) =>
  request<{ message: string; conversation_id: string; task_id?: string | null; bot_id?: string | null; pending_action?: PendingAction | null; files?: FileRef[]; reports?: ReportRef[] }>(
    "POST",
    `/api/v1/actions/${encodeURIComponent(id)}/approve`,
    "Couldn’t approve that.",
    { always, edits },
  );
export const rejectAction = (id: string) =>
  request<{ message?: string }>("POST", `/api/v1/actions/${encodeURIComponent(id)}/reject`, "Couldn’t cancel that.", {});

export function toolLabel(toolName: string): string {
  const names: Record<string, string> = {
    save_note: "Save a note",
    set_reminder: "Set a reminder",
    cancel_reminder: "Cancel a reminder",
    snooze_reminder: "Snooze a reminder",
    forget_memory: "Forget something",
    forget_all_memories: "Forget everything",
    send_email: "Send this email",
    create_calendar_event: "Add this to your calendar",
    save_skill: "Save this skill",
    create_bot: "Create this bot",
    change_bot: "Save these changes",
    browser_open: "Open this website",
    browser_look: "Look at the page",
    browser_click: "Press this on the website",
    browser_fill: "Fill this in on the website",
    browser_hand_over: "Your turn on the website",
    browser_submit: "Press this button on the website",
    browser_sign_in: "Sign in to this website",
    api_get: "Read from this service",
    api_send: "Send this to the service",
    own_app_tools: "See what your app can do",
    own_look: "Look something up in your app",
    own_change: "Change something in your app",
    web_search: "Search the web",
    read_page: "Read this page",
    search_email: "Search your email",
    read_email: "Read this email",
    wait_for_reply: "Wait for a reply",
    list_calendar_events: "Look at your calendar",
    read_google_file: "Read a Google file",
    add_sheet_rows: "Add these rows to the sheet",
    change_sheet_cells: "Change these cells",
    edit_google_file: "Edit this Google file",
    add_slide: "Add this slide",
    create_google_file: "Make this Google file",
  };
  return names[toolName] ?? toolName.replace(/_/g, " ");
}

/** The bot waits while the user does a part themselves, such as logging in. */
export const HAND_OVER = "browser_hand_over";

/** The email a task was waiting for. There is nothing to approve, only to read. */
export const REPLY = "email_reply";

/** These ask every time; the server refuses to change that. */
/** Whether "stop asking" can be offered. An email with files always asks, and so does something that didn’t look like what was asked for. */
export const canAlwaysAllow = ({ tool_name, arguments: args, reason }: Pick<PendingAction, "tool_name" | "arguments" | "reason">): boolean =>
  !reason && !(Array.isArray(args.files) && args.files.length) && !["forget_all_memories", "save_skill", "create_bot", "change_bot", "browser_submit", "api_send", "own_change", HAND_OVER, REPLY].includes(tool_name);

export const askTitle = (a: Pick<PendingAction, "tool_name" | "words">): string => a.words?.title ?? `${toolLabel(a.tool_name)}?`;

// ---------- memory ----------

const PAGE = 200; // the most the server sends at once
export async function fetchMemories(kind = "", q = "", botId = "", offset = 0): Promise<MemoryItem[]> {
  const p = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
  if (kind) p.set("kind", kind);
  if (q) p.set("q", q);
  if (botId) p.set("bot_id", botId);
  const page = await request<MemoryItem[]>("GET", `/api/v1/memories?${p}`, "Couldn’t load your memory.");
  return page.length < PAGE ? page : [...page, ...(await fetchMemories(kind, q, botId, offset + PAGE))];
}
export const updateMemory = (id: string, content: string) =>
  request<MemoryItem>("PATCH", `/api/v1/memories/${id}`, "Couldn’t save that change.", { content });
export const deleteMemory = (id: string) => request<null>("DELETE", `/api/v1/memories/${id}`, "Couldn’t forget that.");
/** One bot's memories, or everything saved about you by any bot. */
export const forgetAllMemories = (botId = "") =>
  request<{ deleted?: number }>("DELETE", withBot("/api/v1/memories", botId), "Couldn’t forget everything.").then((d) => Number(d?.deleted ?? 0));
/** One fact another assistant knew. like: a saved memory that is close to it. */
export type FoundFact = { content: string; kind: string; private: boolean; known: boolean; like_id: string; like: string };
/** The facts in a pasted answer. Saves nothing. Counts as one message. */
export const readImport = (text: string) =>
  request<{ facts: FoundFact[]; left_out: number }>("POST", "/api/v1/memories/import/read", "Couldn’t read that.", { text });
export const saveImport = (facts: { content: string; kind: string; replaces: string | null }[]) =>
  request<{ saved: number; known: number; refused: number }>("POST", "/api/v1/memories/import", "Couldn’t save those facts.", { facts });
export const exportMemories = () =>
  request<{ memories: MemoryItem[] }>("GET", "/api/v1/memories/export", "Couldn’t export your memory.");

// ---------- telegram, notifications, reminders, usage ----------

export const fetchTelegram = () => request<TelegramStatus>("GET", "/api/v1/channels/telegram", "Couldn’t check Telegram.");
export const linkTelegram = () =>
  request<{ url: string; expires_at: string }>("POST", "/api/v1/channels/telegram/link", "Couldn’t start linking Telegram.", {});
export const unlinkTelegram = () => request<null>("DELETE", "/api/v1/channels/telegram", "Couldn’t disconnect Telegram.");

export const fetchGoogle = () => request<GoogleStatus>("GET", "/api/v1/connections/google", "Couldn’t check Google.");
export const startGoogle = (service: GoogleService) =>
  request<{ url: string }>("POST", "/api/v1/connections/google/start", "Couldn’t start connecting Google.", { service });
export const finishGoogle = (code: string, state: string) =>
  request<GoogleStatus>("POST", "/api/v1/connections/google/finish", "Couldn’t finish connecting Google.", { code, state });
export const disconnectGoogle = () =>
  request<{ revoked: boolean }>("DELETE", "/api/v1/connections/google", "Couldn’t disconnect Google.");

/** Apps from python/jarvis_ai/apps/catalog.py, such as GitHub. Everything shown about one comes from there. Each comes back to /apps/<id> after signing in. */
export type AppStatus = {
  id: string;
  name: string;
  configured: boolean;
  status: "active" | "expired" | null;
  account: string | null;
  manage_url: string | null; // where the user picks what Jarvis may see
  manage_label: string;
  about: string;
  can: string[];
  wont: string[];
  lose: string; // what stops when it is disconnected
  rules: BotRule[]; // for a bot made by hand
};
const appPath = (id: string) => `/api/v1/connections/apps/${encodeURIComponent(id)}`;
export const fetchApps = () => request<AppStatus[]>("GET", "/api/v1/connections/apps", "Couldn’t check your apps.");
export const startApp = (id: string) => request<{ url: string }>("POST", `${appPath(id)}/start`, "Couldn’t start connecting.", {});
export const finishApp = (id: string, code: string, state: string) =>
  request<AppStatus>("POST", `${appPath(id)}/finish`, "Couldn’t finish connecting.", { code, state });
/** The app sends people back to a new page, which only knows its id. Its name waits here. */
const CONNECTING = "jarvis_connecting";
export const rememberApp = (name: string) => sessionStorage.setItem(CONNECTING, name);
export const appBeingConnected = () => sessionStorage.getItem(CONNECTING) || "The app";
export const disconnectApp = (id: string) => request<{ revoked: boolean }>("DELETE", appPath(id), "Couldn’t disconnect.");

/** Apps the user added by address. Each comes back to /apps/own after signing in. */
export type OwnTool = { name: string; description: string; version: string; on: boolean; looks_only: boolean; before: string | null };
export type OwnApp = { id: string; name: string; url: string; sign_in: "oauth" | "key" | "none"; signs_in_at: string | null; status: "active" | "expired" | null; bots: string[]; tools: OwnTool[] };
export type OwnApps = { redirect_uri: string; most_on: number; apps: OwnApp[] };
export type NewOwnApp = { name: string; url: string; key: string; client_id: string; client_secret: string };
const OWN = "/api/v1/connections/own-apps";
const ownPath = (id: string) => `${OWN}/${encodeURIComponent(id)}`;
export const fetchOwnApps = () => request<OwnApps>("GET", OWN, "Couldn’t check your own apps.");
export const addOwnApp = (body: NewOwnApp) => request<OwnApp>("POST", OWN, "Couldn’t add the app.", body);
export const startOwnApp = (id: string) => request<{ url: string }>("POST", `${ownPath(id)}/start`, "Couldn’t start connecting.", {});
export const finishOwnApp = (id: string, code: string, state: string) => request<OwnApp>("POST", `${ownPath(id)}/finish`, "Couldn’t finish connecting.", { code, state });
export const refreshOwnApp = (id: string) => request<OwnApp>("POST", `${ownPath(id)}/refresh`, "Couldn’t read its tools.", {});
export const chooseOwnTools = (id: string, tools: Pick<OwnTool, "name" | "version" | "on" | "looks_only">[], bots: string[]) =>
  request<OwnApp>("PUT", ownPath(id), "Couldn’t save.", { tools, bots });
export const removeOwnApp = (id: string) => request<{ removed: boolean }>("DELETE", ownPath(id), "Couldn’t remove it.");
const SIGNING_IN = "jarvis_own_app"; // which one, for the page it comes back to
export const rememberOwnApp = (id: string, name: string) => { sessionStorage.setItem(SIGNING_IN, id); rememberApp(name); };
export const ownAppBeingConnected = () => sessionStorage.getItem(SIGNING_IN) ?? "";

export type ModelProvider = "openai" | "anthropic" | "gemini" | "openrouter";
export type SavedModelKey = { provider: ModelProvider; model: string; hint: string; active: boolean };
export type ModelKeys = { configured: boolean; default: { provider: string; model: string }; keys: SavedModelKey[] };

const keyBody = (key: string) => (key.trim() ? { key: key.trim() } : {}); // left out = use the saved one
export const fetchModelKeys = () => request<ModelKeys>("GET", "/api/v1/model-keys", "Couldn’t load your AI models.");
export const listModels = (provider: ModelProvider, key: string) =>
  request<{ models: string[] }>("POST", "/api/v1/model-keys/models", "Couldn’t check that key.", { provider, ...keyBody(key) });
export const saveModelKey = (provider: ModelProvider, model: string, key: string) =>
  request<ModelKeys>("PUT", `/api/v1/model-keys/${provider}`, "Couldn’t save that key.", { model: model.trim(), ...keyBody(key) });
export const switchModel = (provider: ModelProvider | null) =>
  request<ModelKeys>("POST", "/api/v1/model-keys/active", "Couldn’t switch models.", { provider });
export const deleteModelKey = (provider: ModelProvider) =>
  request<ModelKeys>("DELETE", `/api/v1/model-keys/${provider}`, "Couldn’t remove that key.");

export type PaidPlan = "own_key" | "pro" | "max";
export type Plan = { id: "free" | PaidPlan; name: string; price_inr: number; messages: number; searches: number; tasks: number; routines: number; browser_hours: number; file_mb: number; space_mb: number; pages: number; images: number; /** A month. */ recording_minutes: number; /** In minutes. */ longest_recording: number; videos: number };
export type Used = { used: number; limit: number };
export type Billing = {
  payments: boolean;
  limits_on: boolean;
  plan: Plan["id"];
  own_key_needed: boolean;
  renews_at: string | null;
  cancelled: boolean;
  payment_failed: boolean;
  today: { messages: Used; searches: Used; tasks: Used };
  /** Minutes this month. Null when the browser isn’t set up on the server. */
  browser: Used | null;
  /** Made this month. Null when making images isn’t set up on the server. */
  images: Used | null;
  /** Minutes listened to this month. Null when that isn’t set up on the server. */
  recordings: Used | null;
  /** Made this month. Null when making videos isn’t set up on the server. */
  videos: Used | null;
  plans: Plan[];
};
export type Checkout = { key_id: string; subscription_id: string; name: string };

export const fetchBilling = () => request<Billing>("GET", "/api/v1/billing", "Couldn’t load your plan.");
export const startCheckout = (plan: PaidPlan) => request<Checkout>("POST", "/api/v1/billing/checkout", "Couldn’t start the payment.", { plan });
export const confirmPayment = (subscription_id: string, payment_id: string, signature: string) =>
  request<Billing>("POST", "/api/v1/billing/confirm", "Couldn’t confirm the payment.", { subscription_id, payment_id, signature });
export const cancelPlan = () => request<Billing>("POST", "/api/v1/billing/cancel", "Couldn’t cancel your plan.", {});

export const fetchNotifications = (limit = 30) =>
  request<NotificationItem[]>("GET", `/api/v1/notifications?limit=${limit}`, "Couldn’t load notifications.");

export const fetchReminders = (includeDone = false) =>
  request<ReminderItem[]>("GET", `/api/v1/reminders${includeDone ? "?include_done=true" : ""}`, "Couldn’t load reminders.");

export const fetchUsage = (days = 14) =>
  request<UsageSummary>(
    "GET",
    `/api/v1/usage?days=${days}&tz=${encodeURIComponent(browserTimezone())}`,
    "Couldn’t load usage.",
  );

// ---------- bots ----------

export type Bot = {
  id: string;
  name: string;
  job: string;
  color: string;
  is_main: boolean;
  paused: boolean;
  daily_limit_inr: number | null;
  /** The most one open-ended task may cost. */
  run_limit_inr: number;
  spent_today_inr: number;
  unpriced_calls: number;
  rules: BotRule[];
};
export type RuleChoice = "allow" | "ask" | "never";
export type BotRule = { id: string; label: string; choice: RuleChoice; locked: boolean; warning: string };
export type BotFields = Pick<Bot, "name" | "job" | "color" | "daily_limit_inr" | "run_limit_inr">;

/** The main bot comes first. */
export const fetchBots = () => request<Bot[]>("GET", "/api/v1/bots", "Couldn’t load your bots.");
export const updateBot = (id: string, patch: Partial<BotFields & { paused: boolean; rules: Record<string, RuleChoice> }>) =>
  request<Bot>("PATCH", `/api/v1/bots/${encodeURIComponent(id)}`, "Couldn’t save that bot.", patch);
export const deleteBot = (id: string) => request<null>("DELETE", `/api/v1/bots/${encodeURIComponent(id)}`, "Couldn’t delete that bot.");

// ---------- skills and routines ----------

/** days: 0 = Monday. time: HH:MM in the user's time zone. skip: days off, "2027-01-26 Republic Day". */
export type Schedule = { days: number[]; time: string; skip: string[] };
/** Starts a routine when an email arrives. Any of the senders (addresses or domains), and any of the subjects, and any of the words. */
export type EmailTrigger = { kind: "email"; from: string[]; subject: string[]; words: string[] };
/** Starts a routine when a web page changes. new = something not seen on it before, with any of the words. drop = a lower price, or one of at most `below`. */
export type PageTrigger = { kind: "page"; url: string; watch: "new" | "price" | "drop"; words: string[]; below: number | null };
/** Starts a routine when another app calls its private address. See makeAddress. */
export type WebhookTrigger = { kind: "webhook" };
/** An issue in Linear is made, is assigned to the user, or reaches `status`. team = its name or key. words = any of them in the title. */
export type LinearTrigger = { kind: "linear"; watch: "new" | "assigned" | "status"; status: string; team: string; words: string[] };
/** Something happens on GitHub. repo = owner/name, or "" for all the user picked. branch = only for failed checks. words = any of them in the title. */
export type GitHubTrigger = { kind: "github"; watch: "pull" | "review_asked" | "review" | "issue" | "assigned" | "comment" | "failed"; repo: string; branch: string; words: string[] };
/** Something new is in a Notion database, a Notion page changes, or someone comments on one. */
export type NotionTrigger = { kind: "notion"; watch: "new" | "change" | "comment"; url: string };
export type Trigger = EmailTrigger | PageTrigger | WebhookTrigger | GitHubTrigger | LinearTrigger | NotionTrigger;
/** missing = deleted in Files since. */
export type SkillFile = FileRef & { missing?: boolean };
export type Skill = {
  id: string;
  bot_id: string | null;
  name: string;
  instructions: string;
  steps: string[];
  schedule: Schedule | null;
  /** Instead of a schedule. Neither = only when asked. */
  trigger: Trigger | null;
  /** What the trigger saw last, such as a price. */
  trigger_now?: string | null;
  /** A private address was made. It can't be shown again. */
  has_address?: boolean;
  /** Every bot can use it, each with its own permissions. */
  shared: boolean;
  /** What it brings along, such as a template. */
  files: SkillFile[];
  paused: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_task_id: string | null;
  last_error: string | null;
  runs: number;
};
/** files = ids. */
export type SkillFields = Pick<Skill, "name" | "instructions" | "steps" | "schedule" | "trigger"> & { shared?: boolean; files?: string[] };

export const fetchSkills = () => request<Skill[]>("GET", "/api/v1/skills", "Couldn’t load your skills.");
export const createSkill = (skill: SkillFields & { bot_id: string | null }) => request<Skill>("POST", "/api/v1/skills", "Couldn’t save that skill.", skill);
export const updateSkill = (id: string, patch: Partial<SkillFields & { paused: boolean }>) =>
  request<Skill>("PATCH", `/api/v1/skills/${encodeURIComponent(id)}`, "Couldn’t save that skill.", patch);
export const deleteSkill = (id: string) => request<null>("DELETE", `/api/v1/skills/${encodeURIComponent(id)}`, "Couldn’t delete that skill.");
// ---------- making a bot from a description ----------

export type RoutineSetup = { name: string; instructions: string; schedule: Schedule | null; trigger: Trigger | null; holidays: string };
/** A proposed bot to check. limits: what it can't do. setup: what the user must do first. */
export type BotSetup = Omit<BotFields, "color"> & { rules: BotRule[]; routines: RoutineSetup[]; limits: string[]; setup: string[] };
/** One of: questions to answer first, why it can't be done, or a setup. */
export type BotDraft = { questions: string[]; cannot: string; instead: string; bot: BotSetup | null };

/** Saves nothing. Counts as one message. An empty answer means "you choose". */
export const draftBot = (description: string, answers: { question: string; answer: string }[]) =>
  request<BotDraft>("POST", "/api/v1/bots/draft", "Couldn’t set up that bot.", { description, answers });
/** A ready-made bot. An answer goes into its job. */
export type BotTemplate = { id: string; name: string; about: string; questions: { text: string; example: string }[] };
export const fetchTemplates = () => request<BotTemplate[]>("GET", "/api/v1/bots/templates", "Couldn’t load the ready-made bots.");
/** Its setup to check. Saves nothing and uses no message. */
export const openTemplate = (id: string, answers: string[]) =>
  request<BotSetup>("POST", `/api/v1/bots/templates/${encodeURIComponent(id)}`, "Couldn’t open that one.", { answers });
/** Creates the bot. Its routines start switched off. */
export const buildBot = (bot: BotFields & { rules: Record<string, RuleChoice>; routines: Omit<RoutineSetup, "holidays">[] }) =>
  request<Bot>("POST", "/api/v1/bots/build", "Couldn’t create that bot.", bot);

/** Better instructions, from what the user said about the last result. note: what changing the instructions can't do. */
export type Improved = { instructions: string; steps: string[]; note: string };
/** Saves nothing. Counts as one message. */
export const improveSkill = (id: string, feedback: string) =>
  request<Improved>("POST", `/api/v1/skills/${encodeURIComponent(id)}/improve`, "Couldn’t change the instructions.", { feedback });

/** A list of holidays to approve; nothing is saved by this. */
export const findDaysOff = (about: string) => request<{ days: string[]; url: string }>("POST", "/api/v1/skills/days-off", "Couldn’t look up those days.", { about });
/** A new private address that starts the routine. This is the only time it can be seen, and an older one stops working. */
export async function makeAddress(id: string): Promise<string> {
  const { path } = await request<{ path: string }>("POST", `/api/v1/skills/${encodeURIComponent(id)}/address`, "Couldn’t make an address.", {});
  return `${API_URL || window.location.origin}${path}`;
}
export const runSkill = (id: string) => request<TaskItem>("POST", `/api/v1/skills/${encodeURIComponent(id)}/run`, "Couldn’t start that skill.", {});

// ---------- findings ----------

export type Finding = { id: string; task_id: string; text: string; url: string; created_at: string };
export type ReportItem = { task_id: string; title: string; finished_at: string | null; routine: boolean };
export const fetchFindings = (botId = "") =>
  request<{ reports: ReportItem[]; findings: Finding[] }>("GET", withBot("/api/v1/findings", botId), "Couldn’t load what this bot found.");
export const deleteFinding = (id: string) => request<null>("DELETE", `/api/v1/findings/${encodeURIComponent(id)}`, "Couldn’t remove that.");

// ---------- tasks ----------

export type TaskStatus = "queued" | "running" | "waiting" | "watching" | "done" | "failed" | "cancelled";
export type ModelTier = "big" | "small" | "none";

export type TaskStepItem = {
  id: string;
  idx: number;
  name: string;
  model_tier: ModelTier;
  tool: string | null;
  status: "pending" | "running" | "waiting" | "done" | "failed" | "skipped";
  output: string | null;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  tokens: number;
  cost_usd: number | null;
  started_at: string | null;
  finished_at: string | null;
};

export type TaskItem = {
  id: string;
  title: string;
  request: string;
  status: TaskStatus;
  bot_id: string | null;
  source: string;
  skill_id: string | null;
  /** What started it, such as the email. */
  input?: string | null;
  result: string | null;
  error: string | null;
  sources: string[];
  /** What it made. */
  files?: FileRef[];
  /** The live reports it was the last to change. */
  reports?: ReportRef[];
  /** What it wrote is kept at the top of Files. */
  pinned?: boolean;
  tokens: number;
  cost_usd: number | null;
  steps: TaskStepItem[];
  pending_action: { action_id: string; tool_name: string; arguments: Record<string, unknown>; words?: AskWords | null; editable?: string[]; reason?: string } | null;
  /** What the user added while it was going. read = the task has taken it in. */
  notes?: { text: string; at: string; read: boolean }[];
  /** Open-ended tasks only: what finished means, and why it stopped early. */
  goal: { done_when: string[]; limit_inr: number; stopped: "budget" | "actions" | "stuck" | null } | null;
  /** Set while the task sleeps until one of these people emails back. */
  watching: { senders: string[]; until: string } | null;
  /** The task of the bot that gave it this work. */
  parent_id?: string | null;
  /** The work it gave to other bots. Its own cost has theirs in it. */
  helpers?: { id: string; title: string; bot_id: string | null; status: TaskStatus; cost_usd: number | null }[];
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
};

/** The looks a task can have. "wait" needs the user; "sleep" waits for someone else. */
export type TaskTone = "wait" | "run" | "sleep" | "done" | "fail";
export function taskTone(s: TaskStatus): TaskTone {
  if (s === "waiting") return "wait";
  if (s === "watching") return "sleep";
  if (s === "queued" || s === "running") return "run";
  if (s === "done") return "done";
  return "fail";
}
export const isTaskWorking = (s: TaskStatus): boolean => s === "queued" || s === "running";

export const fetchTasks = (status?: TaskStatus) =>
  request<TaskItem[]>("GET", `/api/v1/tasks?limit=200${status ? `&status=${status}` : ""}`, "Couldn’t load your tasks.");
export const fetchTask = (id: string) =>
  request<TaskItem>("GET", `/api/v1/tasks/${encodeURIComponent(id)}`, "Couldn’t load this task.");
export const createTask = (text: string, botId = "") =>
  request<TaskItem>("POST", "/api/v1/tasks", "Couldn’t start that task.", { request: text, bot_id: botId || null });
export const cancelTask = (id: string) =>
  request<TaskItem>("POST", `/api/v1/tasks/${encodeURIComponent(id)}/cancel`, "Couldn’t stop the task.", {});
export const retryTask = (id: string) =>
  request<TaskItem>("POST", `/api/v1/tasks/${encodeURIComponent(id)}/retry`, "Couldn’t restart the task.", {});

/** Change or add something while the task is going. It reads this before its next step. */
export const addTaskNote = (id: string, text: string) =>
  request<TaskItem>("POST", `/api/v1/tasks/${encodeURIComponent(id)}/notes`, "Couldn’t change the task.", { text });
export const pinTask = (id: string, pinned: boolean) =>
  request<TaskItem>("PUT", `/api/v1/tasks/${encodeURIComponent(id)}/pin`, "Couldn’t pin that.", { pinned });

// ---------- what Jarvis offers to do ----------

/** Nothing happens until the user says yes. days and time are for a routine. */
export type Suggestion = {
  id: string; bot_id: string | null; topic: "email" | "calendar" | "tasks" | "routine"; title: string; text: string;
  /** What a yes starts, word for word. */
  request: string; days: number[] | null; time: string | null; created_at: string;
};
export const fetchSuggestions = () => request<Suggestion[]>("GET", "/api/v1/suggestions", "Couldn’t load what I noticed.");
export const acceptSuggestion = (id: string) =>
  request<{ task_id: string | null; skill_id: string | null }>("POST", `/api/v1/suggestions/${encodeURIComponent(id)}/accept`, "Couldn’t start that.", {});
/** less = and offer nothing about this topic for a month. */
export const dismissSuggestion = (id: string, less = false) =>
  request<null>("POST", `/api/v1/suggestions/${encodeURIComponent(id)}/dismiss`, "Couldn’t dismiss that.", { less });

/** Follow a task over SSE until it finishes or waits for you. Resolves when the stream ends. */
export async function watchTask(id: string, onTask: (t: TaskItem) => void, signal: AbortSignal): Promise<void> {
  const res = await callApi(`/api/v1/tasks/${encodeURIComponent(id)}/stream`, { headers: headers(), signal });
  if (res.status === 401) throw new UnauthorizedError();
  if (!res.ok || !res.body) throw new Error(errorMessage(await parse(res), "Lost touch with this task."));
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buf += decoder.decode(value, { stream: true });
    const blocks = buf.split("\n\n");
    buf = blocks.pop() ?? "";
    for (const block of blocks) {
      const line = block.split("\n").find((l) => l.startsWith("data: "));
      if (!line) continue;
      try {
        const ev = JSON.parse(line.slice(6)) as { type: string; task?: TaskItem };
        if (ev.type === "task" && ev.task) onTask(ev.task);
      } catch {
        // ignore a malformed event; the next one carries the whole task again
      }
    }
  }
}

// ---------- the computer ----------

export type BrowserStatus = {
  set_up: boolean;
  allowed: boolean;
  used_minutes: number;
  limit_minutes: number | null;
  saved_logins: boolean;
  log: { at: string; text: string }[];
  session: {
    id: string;
    task_id: string | null;
    held: boolean;
    ends_by: string;
    view_url: string | null; // anyone with it can control the browser: never show, log or store it
    screen: string | null;
  } | null;
  task: { id: string; title: string; status: TaskStatus; bot_id: string | null; pending_action: TaskItem["pending_action"] } | null;
};

export const fetchBrowser = () => request<BrowserStatus>("GET", "/api/v1/browser", "Couldn’t load the computer.");
export const controlBrowser = (held: boolean) => request<BrowserStatus>("POST", "/api/v1/browser/control", "Couldn’t switch control.", { held });
export const openBrowser = (url: string) => request<BrowserStatus>("POST", "/api/v1/browser/open", "Couldn’t open that site.", { url });
/** A saved login or API key. The password or key itself is never sent back. */
export type VaultKind = "login" | "key";
export type KeySend = "bearer" | "basic" | "header" | "query";
export type VaultItem = { id: string; kind: VaultKind; name: string; host: string; url: string; username: string; send: KeySend | ""; field: string; bots: string[]; broken: boolean; last_used_at: string | null };
export type VaultList = { set_up: boolean; items: VaultItem[] };
export type VaultChange = { kind: VaultKind; name: string; address: string; username: string; secret: string; send: string; field: string; bots: string[] };
export const fetchVault = () => request<VaultList>("GET", "/api/v1/vault", "Couldn’t load your logins.");
/** An empty secret keeps the saved one. */
export const saveVault = (id: string | null, body: VaultChange) => request<VaultList>(id ? "PUT" : "POST", id ? `/api/v1/vault/${encodeURIComponent(id)}` : "/api/v1/vault", "Couldn’t save that.", body);
export const importVault = (logins: { name: string; url: string; username: string; password: string }[], bots: string[]) =>
  request<VaultList & { added: number; updated: number; skipped: number }>("POST", "/api/v1/vault/import", "Couldn’t import those logins.", { logins: JSON.stringify(logins), bots });
export const deleteVault = (ids: string[]) => request<VaultList>("POST", "/api/v1/vault/delete", "Couldn’t delete that.", { ids });
export const clearLogins = () => request<null>("DELETE", "/api/v1/browser/logins", "Couldn’t clear the logins.");

// ---------- Google files ----------

export type GoogleFile = { id: string; name: string; kind: string; url: string; bots: string[] };
export type GoogleFiles = { configured: boolean; status: "active" | "expired" | null; files: GoogleFile[] };
const GOOGLE_FILES = "/api/v1/connections/google-files";
export const fetchGoogleFiles = () => request<GoogleFiles>("GET", GOOGLE_FILES, "Couldn’t check your Google files.");
export const startGoogleFiles = () => request<{ url: string }>("POST", `${GOOGLE_FILES}/start`, "Couldn’t open Google.");
export const finishGoogleFiles = (code: string, state: string, file_ids: string[]) =>
  request<GoogleFiles>("POST", `${GOOGLE_FILES}/finish`, "Couldn’t add those files.", { code, state, file_ids });
export const setGoogleFileBots = (id: string, bots: string[]) =>
  request<GoogleFiles>("PATCH", `${GOOGLE_FILES}/${encodeURIComponent(id)}`, "Couldn’t change who may use it.", { bots });
export const removeGoogleFile = (id: string) =>
  request<GoogleFiles>("DELETE", `${GOOGLE_FILES}/${encodeURIComponent(id)}`, "Couldn’t remove that file.");
export const disconnectGoogleFiles = () =>
  request<{ revoked: boolean }>("DELETE", GOOGLE_FILES, "Couldn’t disconnect your Google files.");
