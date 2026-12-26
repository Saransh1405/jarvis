import { Hand, MessageSquare, Plus } from "lucide-react";
import { Link } from "react-router-dom";
import { BotAvatar, Badge } from "@/components/app/status";
import { botNow, SpendBar } from "@/components/app/bot-form";
import { CardsSkeleton, Page } from "@/components/app/page";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { Button } from "@/components/ui/button";
import { overLimit, useStore } from "@/data/store";
import type { Resource } from "@/data/types";

const NEED: Resource[] = ["bots", "tasks", "routines"];
export default function Bots() {
  const bots = useStore((s) => s.bots);
  const tasks = useStore((s) => s.tasks);
  const routines = useStore((s) => s.routines);
  return (
    <Page title="Bots" description="Give a bot one job. It keeps its own chats and memory, follows the rules you set, and stops at its daily limit." need={NEED} skeleton={<CardsSkeleton />} actions={<Button asChild><Link to="/bots/new"><Plus />New bot</Link></Button>}>
      <ul className="grid gap-4 md:grid-cols-2">
        {bots.map((b) => {
          const now = botNow(b, tasks, overLimit(b));
          const n = routines.filter((r) => r.bot_id === b.id).length;
          return (
            <li key={b.id} className="relative flex flex-col gap-5 rounded-lg border bg-card p-5 transition-colors hover:border-input/70">
              <div className="flex items-start gap-3.5">
                <BotAvatar bot={b} />
                <div className="min-w-0 flex-1">
                  <h2 className="text-base font-semibold"><Link to={`/bots/${b.id}`} className="after:absolute after:inset-0 after:rounded-lg focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring">{b.name}</Link></h2>
                  <p className="line-clamp-2 text-muted-foreground">{b.job || (b.is_main ? "Your main assistant. It handles anything you haven’t given to another bot." : "No job described yet.")}</p>
                </div>
              </div>
              <p className="flex min-h-6 min-w-0 items-center gap-2">
                {now.needsYou ? <Badge className="max-w-full shrink bg-attention-soft text-attention-foreground"><Hand aria-hidden="true" className="shrink-0" /><span className="truncate">{now.text}</span></Badge> : now.working ? <AnimatedShinyText className="truncate">{now.text}</AnimatedShinyText> : <span className="text-muted-foreground">{now.text}{!b.paused && n > 0 && `, with ${n} ${n === 1 ? "routine" : "routines"}`}</span>}
              </p>
              <SpendBar bot={b} />
              <Button asChild variant="outline" size="sm" className="relative z-10 w-fit"><Link to={b.is_main ? "/chat" : `/chat?bot=${b.id}`}><MessageSquare />Chat</Link></Button>
            </li>
          );
        })}
        <li className="flex">
          <Link to="/bots/new" className="flex flex-1 flex-col justify-center gap-1 rounded-lg bg-muted p-6 hover:bg-accent">
            <Plus className="mb-2 size-5 text-link" aria-hidden="true" /><span className="text-base font-semibold">Describe a new bot</span><span className="max-w-[44ch] text-muted-foreground">A price watcher, a news brief, a bill tracker. Say what it should do and Jarvis sets it up.</span>
          </Link>
        </li>
      </ul>
    </Page>
  );
}
