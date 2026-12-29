import { ChartLine, Link2 } from "lucide-react";
import { Link } from "react-router-dom";
import { useNewTask } from "@/components/app/new-task";
import { EmptyState, Page, Rows } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { botOf, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import { agoInline } from "@/lib/format";

const NEED: Resource[] = ["reports", "bots"];
export default function Reports() {
  const reports = useStore((s) => s.reports);
  const bots = useStore((s) => s.bots);
  const newTask = useNewTask();
  return (
    <Page title="Reports" need={NEED} width="narrow" description="Pages with charts and tables that your bots make and keep up to date.">
      {reports.length === 0 ? (
        <EmptyState icon={ChartLine} title="No reports yet" action={<Button onClick={() => newTask({ text: "Make a live report on the gold price in India over the last 30 days, with a chart and a table" })}>Ask for a report</Button>}>Ask Jarvis for a live report on anything you follow, such as prices, sales or a project. A routine can keep it up to date.</EmptyState>
      ) : (
        <Rows>
          {reports.map((r) => (
            <li key={r.id} className="relative flex items-center gap-4 py-3 pr-4 pl-4 hover:bg-muted">
              <ChartLine className="size-5 shrink-0 text-link" aria-hidden="true" />
              <div className="min-w-0 flex-1"><Link to={`/reports/${r.id}`} className="block truncate text-base font-medium after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring">{r.name}</Link><p className="truncate text-muted-foreground">{botOf(bots, r.bot_id).name}, updated {agoInline(r.updated_at)}</p></div>
              {r.shared && <span className="flex shrink-0 items-center gap-1.5 text-muted-foreground"><Link2 className="size-4" aria-hidden="true" />Shared</span>}
            </li>
          ))}
        </Rows>
      )}
    </Page>
  );
}
