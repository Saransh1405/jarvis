import { ListChecks, Plus, Search, SearchX } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { DataTable, type Column } from "@/components/app/data-table";
import { Pick } from "@/components/app/field";
import { useNewTask } from "@/components/app/new-task";
import { EmptyState, Page } from "@/components/app/page";
import { BotAvatar, TaskBadge } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { botOf, isOver, isWorking, stopTask, useStore } from "@/data/store";
import type { Resource, Task, TaskStatus } from "@/data/types";
import { ago, inr, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

const VIEWS = {
  all: ["All", () => true],
  waiting: ["Needs you", (t: Task) => t.status === "waiting"],
  working: ["Working", (t: Task) => isWorking(t) || t.status === "watching"],
  done: ["Done", (t: Task) => t.status === "done"],
  stopped: ["Didn’t finish", (t: Task) => t.status === "failed" || t.status === "cancelled"],
} as const;
type View = keyof typeof VIEWS;
const URGENCY: Record<TaskStatus, number> = { waiting: 0, failed: 1, running: 2, queued: 2, watching: 3, done: 4, cancelled: 5 };

const NEED: Resource[] = ["bots", "tasks"];
export default function Tasks() {
  const tasks = useStore((s) => s.tasks);
  const bots = useStore((s) => s.bots);
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const newTask = useNewTask();
  const confirm = useConfirm();
  const view = (params.get("show") ?? "all") in VIEWS ? ((params.get("show") ?? "all") as View) : "all";
  const bot = params.get("bot") ?? "any";
  const set = (key: string, value: string, none: string) => setParams((p) => { const n = new URLSearchParams(p); if (value === none) n.delete(key); else n.set(key, value); return n; }, { replace: true });

  const inBot = useMemo(() => tasks.filter((t) => (bot === "any" || t.bot_id === bot) && `${t.title} ${t.request}`.toLowerCase().includes(q.trim().toLowerCase())), [tasks, bot, q]);
  const rows = useMemo(() => inBot.filter(VIEWS[view][1]).sort((a, b) => b.updated_at.localeCompare(a.updated_at)), [inBot, view]);

  const columns = useMemo<Column<Task>[]>(() => [
    {
      id: "title", header: "Task", value: (t) => t.title.toLowerCase(), className: "w-full max-w-0 whitespace-normal",
      cell: (t) => (
        <>
          <Link to={`/tasks/${t.id}`} className="block truncate font-medium after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:rounded-sm focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring">{t.title}</Link>
          <span className="mt-1 flex items-center gap-2 text-muted-foreground md:hidden"><TaskBadge status={t.status} watching={t.watching} /><span className="truncate">{ago(t.updated_at)}</span></span>
        </>
      ),
    },
    { id: "status", header: "Status", value: (t) => URGENCY[t.status], cell: (t) => <TaskBadge status={t.status} watching={t.watching} />, className: "max-md:hidden" },
    { id: "bot", header: "Bot", value: (t) => botOf(bots, t.bot_id).name, cell: (t) => <span className="flex items-center gap-2"><BotAvatar bot={botOf(bots, t.bot_id)} size="sm" />{botOf(bots, t.bot_id).name}</span>, className: "max-xl:hidden" },
    { id: "updated", header: "Updated", value: (t) => t.updated_at, cell: (t) => <span className="text-muted-foreground">{ago(t.updated_at)}</span>, className: "max-md:hidden" },
    { id: "cost", header: "Cost", value: (t) => t.cost_inr, cell: (t) => <span className="tnum">{inr(t.cost_inr)}</span>, className: "text-right max-md:hidden" },
  ], [bots]);

  return (
    <Page title="Tasks" need={NEED} description="Everything Jarvis is doing, and everything it has done." actions={<Button onClick={() => newTask({ bot: bot === "any" ? undefined : bot })}><Plus />New task</Button>}>
      {tasks.length === 0 ? (
        <EmptyState icon={ListChecks} title="Hand over your first task" action={<Button onClick={() => newTask()}><Plus />New task</Button>}>Describe something you’d rather not do yourself. Jarvis works on it in the background and shows each step here.</EmptyState>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <div role="group" aria-label="Show" className="-mx-4 flex max-w-[100vw] gap-1 overflow-x-auto px-4 py-1 [scrollbar-width:none] sm:mx-0 sm:px-0">
              {(Object.keys(VIEWS) as View[]).map((v) => {
                const n = inBot.filter(VIEWS[v][1]).length;
                return <button key={v} aria-pressed={v === view} onClick={() => set("show", v, "all")} className={cn("inline-flex h-9 shrink-0 items-center gap-2 rounded-md px-3 font-medium text-muted-foreground hover:bg-accent hover:text-foreground", v === view && "bg-secondary text-foreground")}>{VIEWS[v][0]}<span className="tnum font-normal text-muted-foreground">{n}</span></button>;
              })}
            </div>
            <div className="flex w-full gap-2 sm:ml-auto sm:w-auto">
              <div className="relative flex-1 sm:w-56"><Search className="absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden="true" /><Input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search tasks" aria-label="Search tasks" className="pl-9" /></div>
              {bots.length > 1 && <Pick aria-label="Bot" value={bot} onChange={(b) => set("bot", b, "any")} options={[["any", "Any bot"], ...bots.map((b) => [b.id, b.name] as const)]} />}
            </div>
          </div>
          {rows.length === 0 ? (
            <EmptyState icon={SearchX} title={q ? `No task matches “${q}”` : view === "waiting" ? "Nothing needs you" : "No tasks here"} action={<Button variant="outline" onClick={() => { setQ(""); setParams({}, { replace: true }); }}>Show all tasks</Button>}>
              {q ? "Try fewer words, or look in all tasks." : view === "waiting" ? "When Jarvis needs your OK, the task shows up here and on Home." : "Tasks with this status will show up here."}
            </EmptyState>
          ) : (
            <DataTable
              label="Tasks" rows={rows} columns={columns} rowId={(t) => t.id} rowLabel={(t) => t.title} sort={{ id: "status", desc: false }}
              bulk={inBot.every(isOver) ? undefined : (ids, clear) => {
                const active = rows.filter((t) => ids.includes(t.id) && !isOver(t));
                return active.length === 0 ? <span className="px-2">Already finished</span> : <Button size="sm" variant="ghost" className="hover:bg-background/50" onClick={() => confirm.ask({ title: `Stop ${plural(active.length, "task")}?`, body: "Anything already sent or booked stays that way. You can start a stopped task again.", yes: "Stop", no: "Keep going", onYes: async () => { const done = await Promise.all(active.map((t) => stopTask(t.id))); clear(); const n = done.filter(Boolean).length; if (n) toast.success(`${plural(n, "task")} stopped`); } })}>Stop {plural(active.length, "task")}</Button>;
              }}
            />
          )}
        </>
      )}
      {confirm.dialog}
    </Page>
  );
}
