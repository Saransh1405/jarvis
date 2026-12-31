// What the screens work with. The store turns the gateway's answers (lib/api.ts) into these.
import type * as api from "@/lib/api";

export type { Billing, BotRule, BotSetup, BrowserStatus, Finding, Improved, Plan, RuleChoice, Schedule, TaskStatus, PageTrigger, EmailTrigger, GitHubTrigger, LinearTrigger, NotionTrigger, Trigger, UsageSummary } from "@/lib/api";
export type Provider = api.ModelProvider;
export type PlanId = api.Plan["id"];

/** The main bot is always MAIN here. On the server its chats, tasks and memories have no bot id. */
export type Bot = api.Bot;

export type PendingAction = { action_id: string; tool_name: string; arguments: Record<string, unknown>; words?: api.AskWords | null; editable?: string[]; reason?: string };
export type StepStatus = api.TaskStepItem["status"];
export type TaskStep = { id: string; name: string; status: StepStatus; cost_inr: number };
export type Task = Pick<api.TaskItem, "id" | "title" | "request" | "status" | "result" | "error" | "sources" | "files" | "reports" | "pinned" | "goal" | "watching" | "parent_id" | "notes" | "created_at" | "updated_at"> & {
  helpers: { id: string; title: string; bot_id: string; status: api.TaskStatus; cost_inr: number }[];
  bot_id: string; routine_id: string | null; scheduled: boolean; input?: string | null; steps: TaskStep[]; pending_action: PendingAction | null; cost_inr: number;
};

export type Routine = Omit<api.Skill, "bot_id"> & { bot_id: string };

export type Message = {
  id: string; role: "user" | "assistant"; content: string; at: string;
  pending?: PendingAction; answer?: "approved" | "declined"; error?: boolean;
  /** The plan has run out, so trying again won't help. */
  limit?: boolean;
  /** What came with it, or what it made. */
  files?: api.FileRef[];
  reports?: api.ReportRef[];
  /** The bot this just made or changed. */
  made_bot?: string;
  /** Who said it, in a group chat. */
  by?: { id: string; name: string };
};
/** messages is null until the chat is opened. */
export type Chat = { id: string; title: string; bot_id: string; updated_at: string; messages: Message[] | null; /** The bots of a group chat. Then bot_id is empty. */ group?: string[]; /** Stays the same when a new chat gets its real id. */ key?: string };

export type Memory = Pick<api.MemoryItem, "id" | "kind" | "content" | "source" | "created_at"> & { bot_id: string };
export type Reminder = Pick<api.ReminderItem, "id" | "message" | "due_at" | "recurring">;
export type Notice = { id: string; kind: string; body: string; link: string; at: string };

/** What the screens say about an app. The server says it for apps in python/jarvis_ai/apps/catalog.py, and constants.ts for the rest. */
export type AppInfo = { name: string; about: string; can: string[]; wont: string[]; lose: string };
export type Connection = AppInfo & {
  id: string;
  /** Whose page signs you in, such as Google. */
  owner: string;
  connected: boolean; account: string | null; expired: boolean;
  /** False when this server isn't set up for it. */
  available: boolean;
  /** Where the user picks what Jarvis may see, for apps that have that. */
  manage_url?: string | null; manage_label?: string;
  /** What a bot made by hand may do with it, to begin with. */
  rules?: api.BotRule[];
  /** Gmail can be connected for reading only. */
  read_only?: boolean;
};

/** null until loaded. on = this server keeps files. */
export type Library = Omit<api.FilesInfo, "files"> & { files: StoredFile[] };
export type StoredFile = Omit<api.StoredFile, "bot_id"> & { bot_id: string };

export type ReportHead = Omit<api.ReportHead, "bot_id"> & { bot_id: string };

export type Suggestion = Omit<api.Suggestion, "bot_id"> & { bot_id: string };

export type Settings = {
  name: string; email: string; timezone: string; preferred_channel: "web" | "telegram";
  brief_enabled: boolean; brief_time: string; brief_sections: api.BriefSections;
  check_ins: boolean; quiet_enabled: boolean; quiet_start: string; quiet_end: string; daily_budget_inr: number; shortcuts: boolean;
};

/** Each of these is one answer from the gateway, loaded when a screen needs it. */
export type Resource = "settings" | "bots" | "tasks" | "routines" | "chats" | "memories" | "reminders" | "notices" | "connections" | "models" | "billing" | "usage" | "browser" | "suggestions" | "files" | "reports" | "vault";
export type Load = { ready: boolean; error: string };

export type State = {
  loads: Partial<Record<Resource, Load>>;
  settings: Settings; flags: Record<string, unknown>; bots: Bot[]; tasks: Task[]; routines: Routine[]; chats: Chat[]; memories: Memory[];
  findings: Record<string, api.Finding[]>; reminders: Reminder[]; notices: Notice[]; notices_seen: string; connections: Connection[];
  suggestions: Suggestion[]; models: api.ModelKeys; billing: api.Billing | null; usage: api.UsageSummary | null; browser: api.BrowserStatus | null; library: Library | null; reports: ReportHead[]; vault: api.VaultList | null;
};
