import { ChartLine } from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import type { ReportRef } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Live reports to open, beside a message or on a task. */
export function ReportChips({ reports, className }: { reports?: ReportRef[]; className?: string }) {
  if (!reports?.length) return null;
  return (
    <ul className={cn("flex flex-wrap gap-2", className)} aria-label="Live reports">
      {reports.map((r) => <li key={r.id} className="min-w-0"><Button asChild size="sm" variant="outline" className="max-w-72"><Link to={`/reports/${r.id}`}><ChartLine /><span className="truncate">{r.name}</span></Link></Button></li>)}
    </ul>
  );
}
