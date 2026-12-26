import { CirclePlus, Keyboard, ListChecks, MessageSquare, MessageSquarePlus, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandShortcut } from "@/components/ui/command";
import { refresh, useStore } from "@/data/store";
import { useTheme } from "@/lib/theme";
import { ALL_NAV } from "./nav";
import { useNewTask } from "./new-task";
import { BotAvatar } from "./status";

type Props = { open: boolean; onOpenChange: (o: boolean) => void; onShortcuts: () => void };
/** Find anything, or do anything, from the keyboard. */
export function CommandMenu({ open, onOpenChange, onShortcuts }: Props) {
  const navigate = useNavigate();
  const newTask = useNewTask();
  const { setTheme } = useTheme();
  const [q, setQ] = useState("");
  const tasks = useStore((s) => s.tasks);
  const chats = useStore((s) => s.chats);
  const bots = useStore((s) => s.bots);
  useEffect(() => { if (open) void refresh("chats"); }, [open]);
  const run = (f: () => void) => () => { onOpenChange(false); setQ(""); f(); };
  const go = (to: string) => run(() => navigate(to));
  const dark = document.documentElement.classList.contains("dark");

  return (
    <CommandDialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) setQ(""); }} title="Search" description="Find a task, chat, bot or screen" showCloseButton={false} className="top-[12vh] translate-y-0 sm:max-w-xl">
      <CommandInput value={q} onValueChange={setQ} placeholder="Search, or type what you need" />
      <CommandList className="max-h-[min(26rem,60vh)]">
        {q.trim().length < 3 && <CommandEmpty>No screen, task or chat matches that.</CommandEmpty>}
        <CommandGroup heading="Do">
          <CommandItem onSelect={run(() => newTask())}><CirclePlus />New task<CommandShortcut>N</CommandShortcut></CommandItem>
          <CommandItem onSelect={go("/chat")}><MessageSquarePlus />New chat</CommandItem>
          <CommandItem onSelect={go("/bots/new")}><BotAvatar bot={{ name: "+", color: "#475069", paused: false }} size="sm" />New bot</CommandItem>
          <CommandItem onSelect={run(() => setTheme(dark ? "light" : "dark"))}>{dark ? <Sun /> : <Moon />}Switch to {dark ? "light" : "dark"} theme</CommandItem>
          <CommandItem onSelect={run(onShortcuts)}><Keyboard />Keyboard shortcuts<CommandShortcut>?</CommandShortcut></CommandItem>
        </CommandGroup>
        <CommandGroup heading="Go to">
          {ALL_NAV.map((n) => <CommandItem key={n.to} value={`${n.label} ${n.about}`} onSelect={go(n.to)}><n.icon />{n.label}<CommandShortcut>G {n.key.toUpperCase()}</CommandShortcut></CommandItem>)}
        </CommandGroup>
        {tasks.length > 0 && <CommandGroup heading="Tasks">{tasks.slice(0, 30).map((t) => <CommandItem key={t.id} value={`${t.title} ${t.id}`} onSelect={go(`/tasks/${t.id}`)}><ListChecks /><span className="truncate">{t.title}</span></CommandItem>)}</CommandGroup>}
        {chats.length > 0 && <CommandGroup heading="Chats">{chats.map((c) => <CommandItem key={c.id} value={`${c.title} ${c.id}`} onSelect={go(`/chat/${c.id}`)}><MessageSquare /><span className="truncate">{c.title}</span></CommandItem>)}</CommandGroup>}
        <CommandGroup heading="Bots">{bots.map((b) => <CommandItem key={b.id} value={`${b.name} ${b.id}`} onSelect={go(`/bots/${b.id}`)}><BotAvatar bot={b} size="sm" />{b.name}</CommandItem>)}</CommandGroup>
        {q.trim().length > 2 && (
          <CommandGroup heading="Jarvis" forceMount>
            <CommandItem forceMount value="jarvis-ask" onSelect={go(`/chat?q=${encodeURIComponent(q.trim())}`)}><MessageSquare /><span className="truncate">Ask “{q.trim()}”</span></CommandItem>
            <CommandItem forceMount value="jarvis-task" onSelect={run(() => newTask({ text: q.trim() }))}><CirclePlus /><span className="truncate">Start a task: “{q.trim()}”</span></CommandItem>
          </CommandGroup>
        )}
      </CommandList>
    </CommandDialog>
  );
}
