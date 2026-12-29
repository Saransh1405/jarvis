import { Link2Off } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Logo } from "@/components/app/logo";
import { EmptyState, ListSkeleton } from "@/components/app/page";
import { ReportBlocks } from "@/components/app/report-blocks";
import { Button } from "@/components/ui/button";
import { ApiError, fetchSharedReport, type SharedReport } from "@/lib/api";
import { agoInline } from "@/lib/format";

/** What someone with a link sees. No sign-in, and nothing to press. The key is after # in the address. */
export default function SharedReportPage() {
  const key = useLocation().hash.slice(1);
  const [report, setReport] = useState<SharedReport | null>(null);
  const [problem, setProblem] = useState<{ text: string; gone: boolean } | null>(null);
  const load = useCallback(() => {
    fetchSharedReport(key).then((r) => { setReport(r); setProblem(null); }, (e: Error) => {
      const gone = e instanceof ApiError && e.status === 404;
      if (gone) setReport(null); // it was switched off
      setProblem({ text: e.message, gone });
    });
  }, [key]);
  useEffect(() => {
    setReport(null);
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 5 * 60_000);
    return () => clearInterval(timer);
  }, [load]);
  useEffect(() => {
    document.title = report ? `${report.name} | Jarvis` : "Shared report | Jarvis";
    const robots = Object.assign(document.createElement("meta"), { name: "robots", content: "noindex" });
    document.head.append(robots);
    return () => robots.remove();
  }, [report]);

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pt-6 pb-16 sm:px-8">
      <Link to="/" aria-label="Jarvis, home" className="mb-8 inline-flex rounded-sm"><Logo /></Link>
      <main>
        {report ? (
          <>
            <header className="mb-8"><h1 className="text-2xl font-semibold tracking-[-0.022em] [overflow-wrap:anywhere]">{report.name}</h1><p className="mt-1.5 text-muted-foreground">Updated {agoInline(report.updated_at)}</p></header>
            <ReportBlocks blocks={report.blocks} />
            <p className="mt-12 border-t pt-4 text-xs text-muted-foreground">Someone made this with Jarvis, an AI assistant, and shared it with you. Check anything important.</p>
          </>
        ) : problem ? (
          <div role="alert"><EmptyState icon={Link2Off} title={problem.gone ? "This link doesn’t open anything" : "The report didn’t load"} action={problem.gone ? undefined : <Button onClick={() => { setProblem(null); load(); }}>Try again</Button>}>{problem.gone ? "The person who shared it may have switched it off. Ask them for a new link." : problem.text}</EmptyState></div>
        ) : <div role="status" aria-label="Loading the report"><ListSkeleton /></div>}
      </main>
    </div>
  );
}
