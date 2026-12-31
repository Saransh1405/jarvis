import { Check, CircleDashed, Clock, Hand, Loader, Square, TriangleAlert, type LucideIcon } from "lucide-react";
import { BOT_COLORS } from "@/data/constants";
import type { Bot, StepStatus, Task, TaskStatus } from "@/data/types";
import { cn } from "@/lib/utils";

type Look = { label: string; icon: LucideIcon; tone: string };
export const TASK_LOOK: Record<TaskStatus, Look> = {
  waiting: { label: "Needs you", icon: Hand, tone: "text-attention-foreground bg-attention-soft" },
  running: { label: "Working", icon: Loader, tone: "text-selected-foreground bg-selected" },
  queued: { label: "Starting", icon: Loader, tone: "text-selected-foreground bg-selected" },
  watching: { label: "Awaiting reply", icon: Clock, tone: "text-foreground bg-secondary" },
  done: { label: "Done", icon: Check, tone: "text-success bg-success-soft" },
  failed: { label: "Didn’t finish", icon: TriangleAlert, tone: "text-destructive bg-destructive-soft" },
  cancelled: { label: "Stopped", icon: Square, tone: "text-muted-foreground bg-secondary" },
};

export function Badge({ className, ...props }: React.ComponentProps<"span">) {
  return <span className={cn("inline-flex w-fit shrink-0 items-center gap-1.5 rounded-sm px-2 py-0.5 text-xs font-medium whitespace-nowrap [&_svg]:size-3.5", className)} {...props} />;
}
/** A task that sleeps without an email to wait for has handed work to another bot. */
export function TaskBadge({ status, watching }: { status: TaskStatus; watching?: Task["watching"] }) {
  const { label, icon: Icon, tone } = status === "watching" && watching === null ? { ...TASK_LOOK.watching, label: "Waiting on a bot" } : TASK_LOOK[status];
  return <Badge className={tone}><Icon aria-hidden="true" className={cn((status === "running" || status === "queued") && "animate-spin [animation-duration:2.4s]")} />{label}</Badge>;
}

export function StepIcon({ status }: { status: StepStatus }) {
  const base = "grid size-6 shrink-0 place-items-center rounded-full [&_svg]:size-3.5";
  if (status === "done") return <span className={cn(base, "bg-success-soft text-success")}><Check strokeWidth={2.5} aria-label="Done" /></span>;
  if (status === "running") return <span className={cn(base, "bg-selected text-selected-foreground")}><Loader className="animate-spin [animation-duration:2.4s]" aria-label="In progress" /></span>;
  if (status === "waiting") return <span className={cn(base, "bg-attention text-[#131a30]")}><Hand aria-label="Waiting" /></span>;
  if (status === "failed") return <span className={cn(base, "bg-destructive-soft text-destructive")}><TriangleAlert aria-label="Failed" /></span>;
  return <span className={cn(base, "text-muted-foreground")}><CircleDashed aria-label={status === "skipped" ? "Skipped" : "Not started"} /></span>;
}

/** Bots keep one stored colour. Dark mode shows its brighter partner. */
export const botColor = (c: string) => ({ "--bot": c, "--bot-dark": BOT_COLORS.find(([x]) => x === c)?.[2] ?? c }) as React.CSSProperties;
/** A group chat's bots: the first two, one over the other. */
export function GroupAvatar({ bots }: { bots: Pick<Bot, "name" | "color" | "paused">[] }) {
  if (!bots.length) return <BotAvatar bot={{ name: "?", color: "#475069", paused: true }} size="sm" />;
  return (
    <span aria-hidden="true" className="relative block size-6 shrink-0">
      {bots.slice(0, 2).map((b, i) => <span key={i} style={botColor(b.color)} className={cn("absolute grid size-4 place-items-center rounded-xs bg-(--bot) text-[0.625rem] leading-none font-semibold text-white ring-2 ring-background dark:bg-(--bot-dark) dark:text-[#141211]", i ? "right-0 bottom-0" : "top-0 left-0")}>{b.name.trim()[0]?.toUpperCase() ?? "?"}</span>)}
    </span>
  );
}
export function BotAvatar({ bot, size = "md" }: { bot: Pick<Bot, "name" | "color" | "paused">; size?: "sm" | "md" | "lg" }) {
  return (
    <span
      aria-hidden="true"
      style={botColor(bot.color)}
      className={cn("grid shrink-0 place-items-center bg-(--bot) font-semibold text-white dark:bg-(--bot-dark) dark:text-[#141211]", bot.paused && "opacity-55 grayscale", size === "sm" ? "size-6 rounded-sm text-xs" : size === "md" ? "size-10 rounded-lg text-base" : "size-14 rounded-xl text-2xl")}
    >
      {bot.name.trim()[0]?.toUpperCase() ?? "?"}
    </span>
  );
}
