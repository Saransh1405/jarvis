import { Bell, BellOff, Check, Ellipsis, Laptop, LogOut, Moon, Plus, Search, Sun, WifiOff } from "lucide-react";
import { Suspense, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Crash } from "@/components/app/crash";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { isWorking, plansLink, readNotices, refresh, useLiveUpdates, useNeed, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import { SHOW_HARDCODED_UI } from "@/lib/api";
import { signOut } from "@/lib/auth";
import { agoInline, plural } from "@/lib/format";
import type { PreviewMode } from "@/lib/preview-mode";
import { setPreviewMode, usePreviewMode } from "@/lib/screen";
import { useTheme, type Theme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { CommandMenu } from "./command-menu";
import { Logo } from "./logo";
import { ACCOUNT, ALL_NAV, DAILY, LIBRARY, type NavItem } from "./nav";
import { useNewTask } from "./new-task";
import { ListSkeleton } from "./page";

const isMac = /Mac|iPhone|iPad/.test(navigator.userAgent);
const Kbd = ({ children }: { children: string }) => <kbd className="inline-grid h-5.5 min-w-5.5 place-items-center rounded-xs border bg-background px-1.5 font-sans text-xs text-muted-foreground">{children}</kbd>;

function SideLink({ item, count }: { item: NavItem; count?: number }) {
  return (
    <NavLink to={item.to} className={({ isActive }) => cn("flex h-9 items-center gap-2.5 rounded-md px-2.5 font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground [&_svg]:size-[1.125rem]", isActive && "bg-background text-foreground shadow-sm hover:bg-background dark:bg-accent dark:shadow-none")}>
      <item.icon aria-hidden="true" strokeWidth={1.9} />
      <span className="flex-1">{item.label}</span>
      {count ? <span className="tnum grid h-5 min-w-5 place-items-center rounded-full bg-attention px-1.5 text-xs font-semibold text-[#131a30]"><span className="sr-only">Needs you: </span>{count}</span> : null}
    </NavLink>
  );
}

const NOTICE: Record<string, string> = { approval: "Needs you", task: "Task", brief: "Morning brief", daily_brief: "Morning brief", reminder: "Reminder", routine: "Routine", video: "Video", memory: "Saved to memory" };
function Notifications() {
  const notices = useStore((s) => s.notices);
  const [open, setOpen] = useState(false);
  const [fresh, setFresh] = useState<string[]>([]);
  const seen = useStore((s) => s.notices_seen);
  const problem = useStore((s) => s.loads.notices);
  const unread = notices.filter((n) => n.at > seen);
  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o) { setFresh(unread.map((n) => n.id)); readNotices(); void refresh("notices"); } }}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="icon-sm" className="relative" aria-label={unread.length ? `Notifications, ${unread.length} new` : "Notifications"}>
          <Bell />{unread.length > 0 && <span className="absolute top-1.5 right-1.5 size-2.5 rounded-full border-2 border-sidebar bg-data" />}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" collisionPadding={12} className="w-[min(24rem,calc(100vw-1.5rem))] rounded-xl p-0">
        <h2 className="px-4 pt-4 pb-2 text-base font-semibold">Notifications</h2>
        {problem && !problem.ready ? <p role="alert" className="px-4 pt-1 pb-5 text-muted-foreground">{problem.error}</p> : notices.length === 0 ? (
          <div className="flex gap-3 px-4 pt-1 pb-5 text-muted-foreground"><BellOff className="mt-0.5 size-4 shrink-0" aria-hidden="true" />Nothing yet. Reminders, routine results, email replies and your morning brief show up here.</div>
        ) : (
          <ul className="max-h-[min(26rem,60vh)] overflow-y-auto p-2 pt-0">
            {notices.map((n) => (
              <li key={n.id}>
                <Link to={n.link} onClick={() => setOpen(false)} className="flex gap-3 rounded-md p-2.5 hover:bg-accent">
                  <span aria-hidden="true" className={cn("mt-1.5 size-2 shrink-0 rounded-full", fresh.includes(n.id) ? "bg-data" : "bg-transparent")} />
                  <span className="min-w-0"><span className="line-clamp-4 [overflow-wrap:anywhere] whitespace-pre-line">{n.body}</span><span className="text-xs text-muted-foreground">{NOTICE[n.kind] ?? "Jarvis"}, {agoInline(n.at)}</span></span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}

const MODES: [PreviewMode, string][] = [["sample", "Sample data"], ["empty", "New, empty account"], ["loading", "Loading"], ["error", "Can’t connect"]];
function AccountMenu({ onShortcuts }: { onShortcuts: () => void }) {
  const { name, email } = useStore((s) => s.settings);
  const { theme, setTheme } = useTheme();
  const mode = usePreviewMode();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="flex w-full items-center gap-2.5 rounded-md p-2 text-left hover:bg-accent data-[state=open]:bg-accent">
        <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-full bg-foreground text-xs font-semibold text-background">{(name || email || "You")[0]?.toUpperCase()}</span>
        <span className="min-w-0 flex-1"><span className="block truncate font-medium">{name || "Your account"}</span>{email && <span className="block truncate text-xs text-muted-foreground">{email}</span>}</span>
        <Ellipsis className="size-4 text-muted-foreground" aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Theme</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={theme} onValueChange={(t) => setTheme(t as Theme)}>
          <DropdownMenuRadioItem value="light"><Sun />Light</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark"><Moon />Dark</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="system"><Laptop />Same as this device</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        {SHOW_HARDCODED_UI && <><DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Preview this design with</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={mode} onValueChange={(m) => setPreviewMode(m as PreviewMode)}>
          {MODES.map(([v, label]) => <DropdownMenuRadioItem key={v} value={v}>{label}</DropdownMenuRadioItem>)}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator /></>}
        <DropdownMenuItem onSelect={onShortcuts}>Keyboard shortcuts</DropdownMenuItem>
        <DropdownMenuItem onSelect={signOut}><LogOut />Sign out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const f = () => setOnline(navigator.onLine);
    window.addEventListener("online", f);
    window.addEventListener("offline", f);
    return () => { window.removeEventListener("online", f); window.removeEventListener("offline", f); };
  }, []);
  return online;
}

/** Every screen needs these: who you are, your bots, and what is waiting for you. */
const ALWAYS: Resource[] = ["settings", "bots", "tasks", "notices"];

export function Shell() {
  useNeed(ALWAYS);
  useLiveUpdates();
  const tasks = useStore((s) => s.tasks);
  const shortcutsOn = useStore((s) => s.settings.shortcuts);
  const waiting = tasks.filter((t) => t.status === "waiting").length;
  const working = tasks.filter(isWorking).length;
  const [search, setSearch] = useState(false);
  const [keys, setKeys] = useState(false);
  const [more, setMore] = useState(false);
  const newTask = useNewTask();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  const online = useOnline();
  useEffect(() => { plansLink.open = () => navigate("/settings/plan"); }, [navigate]);
  const inChat = pathname.startsWith("/chat");

  // A new screen starts at the top, with the keyboard inside it.
  useEffect(() => {
    if (first.current) return void (first.current = false);
    window.scrollTo(0, 0);
    if (!inChat) main.current?.focus({ preventScroll: true });
  }, [pathname, inChat]);

  // Deleting or dismissing removes the button that was just used. Keep the keyboard on the page, not back at the top.
  useEffect(() => {
    let t = 0;
    const onClick = () => {
      clearTimeout(t);
      t = window.setTimeout(() => { if (document.activeElement === document.body) main.current?.focus({ preventScroll: true }); }, 400);
    };
    document.addEventListener("click", onClick);
    return () => { clearTimeout(t); document.removeEventListener("click", onClick); };
  }, []);

  useEffect(() => {
    let g = 0;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        return setSearch((o) => !o);
      }
      const el = e.target as HTMLElement;
      if (!shortcutsOn || e.metaKey || e.ctrlKey || e.altKey || el.closest("input, textarea, select, [contenteditable], [role='dialog'], [role='alertdialog'], [role='menu'], [role='listbox']")) return;
      if (e.key === "?") return setKeys(true);
      if (Date.now() - g < 1200) {
        const to = ALL_NAV.find((n) => n.key === e.key.toLowerCase());
        g = 0;
        if (to) { e.preventDefault(); navigate(to.to); }
        return;
      }
      if (e.key === "g") g = Date.now();
      if (e.key === "n") { e.preventDefault(); newTask(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [navigate, newTask, shortcutsOn]);

  const tabs = [DAILY[0]!, DAILY[1]!, DAILY[2]!, DAILY[3]!];
  const inMore = !tabs.some((t) => pathname.startsWith(t.to));

  return (
    <div className="lg:grid lg:grid-cols-[15.5rem_minmax(0,1fr)]">
      <a href="#main" className="fixed top-2 left-2 z-60 -translate-y-20 rounded-md bg-primary px-4 py-2 font-medium text-primary-foreground focus:translate-y-0">Skip to content</a>

      <aside className="sticky top-0 hidden h-dvh flex-col border-r bg-sidebar lg:flex">
        <div className="flex items-center justify-between px-4 pt-4 pb-3">
          <Link to="/home" className="rounded-sm" aria-label={waiting ? `Jarvis, home. ${plural(waiting, "thing")} waiting for you` : "Jarvis, home"}><Logo needsYou={waiting > 0} /></Link>
          <Notifications />
        </div>
        <div className="flex gap-2 px-3 pb-4">
          <button onClick={() => setSearch(true)} className="flex h-9 min-w-0 flex-1 items-center gap-2 rounded-md border bg-background px-2.5 text-muted-foreground hover:border-input/60">
            <Search className="size-4" aria-hidden="true" /><span className="flex-1 text-left">Search</span><span className="text-xs" aria-hidden="true">{isMac ? "⌘K" : "Ctrl K"}</span>
          </button>
          <Button size="icon-sm" aria-label="New task" title="New task" onClick={() => newTask()}><Plus /></Button>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-6 overflow-y-auto px-3 py-0.5">
          {[DAILY, LIBRARY, ACCOUNT].map((group, i) => <ul key={i} className="space-y-0.5">{group.map((n) => <li key={n.to}><SideLink item={n} count={n.to === "/tasks" ? waiting : undefined} /></li>)}</ul>)}
        </nav>
        {working > 0 && <Link to="/tasks?show=working" className="mx-3 mb-1 rounded-md px-2.5 py-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground">{plural(working, "task")} running in the background</Link>}
        <div className="border-t p-2"><AccountMenu onShortcuts={() => setKeys(true)} /></div>
      </aside>

      <div className="flex min-h-dvh min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b bg-background px-4 pt-[env(safe-area-inset-top)] sm:px-8 lg:hidden">
          <Link to="/home" aria-label="Jarvis, home" className="rounded-sm"><Logo needsYou={waiting > 0} /></Link>
          <div className="flex gap-1">
            <Button variant="ghost" size="icon" aria-label="Search" onClick={() => setSearch(true)}><Search /></Button>
            <Button variant="ghost" size="icon" aria-label="New task" onClick={() => newTask()}><Plus /></Button>
            <Notifications />
          </div>
        </header>
        {!online && <p role="status" className="flex items-center justify-center gap-2 bg-foreground px-4 py-2 text-center font-medium text-background"><WifiOff className="size-4" aria-hidden="true" />You’re offline. Tasks keep running, and this page catches up when you’re back.</p>}
        <main id="main" ref={main} tabIndex={-1} className={cn("flex min-w-0 flex-1 flex-col outline-none", !inChat && "pb-20 lg:pb-0")}>
          <Crash key={pathname.split("/")[1]}><Suspense fallback={<div className="mx-auto w-full max-w-6xl px-4 pt-10 sm:px-8"><ListSkeleton /></div>}><Outlet /></Suspense></Crash>
        </main>
      </div>

      <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t bg-background pb-[env(safe-area-inset-bottom)] lg:hidden">
        {tabs.map((n) => (
          <NavLink key={n.to} to={n.to} className={({ isActive }) => cn("relative flex h-15 flex-col items-center justify-center gap-1 text-xs font-medium text-muted-foreground -outline-offset-2", isActive && "text-link")}>
            <n.icon className="size-5.5" strokeWidth={1.9} aria-hidden="true" />{n.label}
            {n.to === "/tasks" && waiting > 0 && <span className="tnum absolute top-1.5 left-1/2 ml-1.5 grid h-4.5 min-w-4.5 place-items-center rounded-full border-2 border-background bg-attention px-1 text-[0.6875rem] leading-none font-bold text-[#131a30]"><span className="sr-only">Needs you: </span>{waiting}</span>}
          </NavLink>
        ))}
        <button onClick={() => setMore(true)} aria-haspopup="dialog" className={cn("flex h-15 flex-col items-center justify-center gap-1 text-xs font-medium text-muted-foreground -outline-offset-2", inMore && "text-link")}><Ellipsis className="size-5.5" aria-hidden="true" />More</button>
      </nav>

      <Sheet open={more} onOpenChange={setMore}>
        <SheetContent side="bottom" className="max-h-[88dvh] gap-2 overflow-y-auto rounded-t-2xl pb-[max(1rem,env(safe-area-inset-bottom))] lg:hidden">
          <SheetHeader className="pb-0"><SheetTitle className="text-lg">More</SheetTitle><SheetDescription className="sr-only">The rest of Jarvis, and your account</SheetDescription></SheetHeader>
          <ul className="px-2">
            {[DAILY[4]!, ...LIBRARY, ...ACCOUNT].map((n) => <li key={n.to}><Link to={n.to} onClick={() => setMore(false)} className="flex items-center gap-3.5 rounded-lg px-3 py-2.5 hover:bg-accent"><n.icon className="size-5 text-muted-foreground" aria-hidden="true" /><span><span className="block font-medium">{n.label}</span><span className="block text-xs text-muted-foreground">{n.about}</span></span></Link></li>)}
          </ul>
          <div className="border-t px-3 pt-2"><AccountMenu onShortcuts={() => { setMore(false); setKeys(true); }} /></div>
        </SheetContent>
      </Sheet>

      <CommandMenu open={search} onOpenChange={setSearch} onShortcuts={() => setKeys(true)} />
      <Dialog open={keys} onOpenChange={setKeys}>
        <DialogContent>
          <DialogHeader><DialogTitle>Keyboard shortcuts</DialogTitle><DialogDescription>You can turn off the single-key ones in Settings.</DialogDescription></DialogHeader>
          <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
            {[["Search and commands", [isMac ? "⌘" : "Ctrl", "K"]], ["New task", ["N"]], ["This list", ["?"]], ...ALL_NAV.map((n) => [n.label, ["G", n.key.toUpperCase()]])].map(([label, ks]) => (
              <div key={label as string} className="flex items-center justify-between gap-4"><dt>{label as string}</dt><dd className="flex gap-1">{(ks as string[]).map((k) => <Kbd key={k}>{k}</Kbd>)}</dd></div>
            ))}
          </dl>
          {!shortcutsOn && <p className="flex gap-2 text-muted-foreground"><Check className="mt-0.5 size-4" aria-hidden="true" />Single-key shortcuts are off right now.</p>}
        </DialogContent>
      </Dialog>
    </div>
  );
}
