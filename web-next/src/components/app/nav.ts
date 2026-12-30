import { Blocks, Bot, BrainCircuit, ChartLine, ChartNoAxesColumn, FileText, Globe, House, KeyRound, ListChecks, MessageSquare, Repeat, Settings, type LucideIcon } from "lucide-react";

export type NavItem = { to: string; label: string; icon: LucideIcon; key: string; about: string };
/** What people do every day. */
export const DAILY: NavItem[] = [
  { to: "/home", label: "Home", icon: House, key: "h", about: "What needs you and what’s happening" },
  { to: "/chat", label: "Chat", icon: MessageSquare, key: "c", about: "Ask a question or hand something over" },
  { to: "/tasks", label: "Tasks", icon: ListChecks, key: "t", about: "Everything Jarvis is doing or has done" },
  { to: "/bots", label: "Bots", icon: Bot, key: "b", about: "Helpers with one job each" },
  { to: "/routines", label: "Routines", icon: Repeat, key: "r", about: "Work that repeats by itself" },
];
/** What Jarvis knows and can reach. */
export const LIBRARY: NavItem[] = [
  { to: "/memory", label: "Memory", icon: BrainCircuit, key: "m", about: "What Jarvis remembers about you" },
  { to: "/files", label: "Files", icon: FileText, key: "f", about: "What you attached and what Jarvis made" },
  { to: "/reports", label: "Reports", icon: ChartLine, key: "p", about: "Pages with charts that your bots keep up to date" },
  { to: "/browser", label: "Browser", icon: Globe, key: "w", about: "Watch or take over the bots’ browser" },
  { to: "/logins", label: "Logins", icon: KeyRound, key: "l", about: "Passwords and API keys your bots can use without seeing them" },
  { to: "/apps", label: "Apps", icon: Blocks, key: "a", about: "Google, GitHub, Telegram and other connections" },
];
export const ACCOUNT: NavItem[] = [
  { to: "/usage", label: "Usage", icon: ChartNoAxesColumn, key: "u", about: "What Jarvis costs you, day by day" },
  { to: "/settings", label: "Settings", icon: Settings, key: "s", about: "Your details, morning brief, plan and privacy" },
];
export const ALL_NAV = [...DAILY, ...LIBRARY, ...ACCOUNT];
