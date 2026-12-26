import { ArrowLeft, CloudOff, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useScreen, useTitle } from "@/lib/screen";
import type { Resource } from "@/data/types";
import { cn } from "@/lib/utils";

type PageProps = {
  title: string; description?: ReactNode; actions?: ReactNode; back?: { to: string; label: string };
  /** What the screen shows, so it can be loaded first. Leave out for screens with nothing to load. */
  need?: readonly Resource[]; skeleton?: ReactNode; width?: "narrow" | "wide"; children: ReactNode; header?: ReactNode;
};
/** Every screen's frame: one heading, its actions, then loading, error or content. */
export function Page({ title, description, actions, back, need = [], skeleton, width = "wide", header, children }: PageProps) {
  useTitle(title);
  const { status, error, retry } = useScreen(need);
  return (
    <div className={cn("mx-auto w-full px-4 pt-6 pb-16 sm:px-8 lg:pt-10", width === "narrow" ? "max-w-3xl" : "max-w-6xl")}>
      {back && (
        <Link to={back.to} className="mb-4 -ml-1 inline-flex min-h-8 items-center gap-1.5 rounded-sm px-1 text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" aria-hidden="true" /> {back.label}
        </Link>
      )}
      {header ?? (
        <header className="mb-7 flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
          <div className="min-w-0 flex-1 basis-72">
            <h1 className="text-2xl font-semibold tracking-[-0.022em]">{title}</h1>
            {description && <p className="mt-1.5 max-w-[74ch] text-base text-muted-foreground">{description}</p>}
          </div>
          {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
        </header>
      )}
      {status === "loading" ? <div role="status" aria-label={`Loading ${title}`}>{skeleton ?? <ListSkeleton />}</div> : status === "error" ? <LoadError what={title} why={error} retry={retry} /> : children}
    </div>
  );
}

export function Section({ title, action, children, className, note }: { title: string; note?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("min-w-0", className)}>
      <div className="mb-3 flex min-h-9 items-center justify-between gap-4">
        <h2 className="text-lg font-semibold tracking-[-0.012em]">{title}</h2>
        {action}
      </div>
      {note && <p className="-mt-2 mb-4 max-w-[62ch] text-muted-foreground">{note}</p>}
      {children}
    </section>
  );
}

/** Rows inside one quiet frame, divided by hairlines. */
export function Rows({ className, ...props }: React.ComponentProps<"ul">) {
  return <ul className={cn("divide-y overflow-hidden rounded-lg border bg-card", className)} {...props} />;
}

export function EmptyState({ icon: Icon, title, children, action, className }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-start gap-5 rounded-xl bg-muted p-6 sm:flex-row sm:p-8", className)}>
      <span className="grid size-11 shrink-0 place-items-center rounded-lg bg-background text-link shadow-sm"><Icon className="size-5" aria-hidden="true" /></span>
      <div className="min-w-0">
        <h2 className="text-lg font-semibold tracking-[-0.012em]">{title}</h2>
        <div className="mt-1 max-w-[56ch] text-muted-foreground">{children}</div>
        {action && <div className="mt-5 flex flex-wrap gap-2">{action}</div>}
      </div>
    </div>
  );
}

export function LoadError({ what, why, retry }: { what: string; why: string; retry: () => void }) {
  return (
    <div role="alert">
      <EmptyState icon={CloudOff} title={`${what} didn’t load`} action={<Button onClick={retry}>Try again</Button>}>
        {why} Your tasks keep running and nothing is lost.
      </EmptyState>
    </div>
  );
}

export function ListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="divide-y rounded-lg border">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4 p-4">
          <Skeleton className="size-9 rounded-md" />
          <div className="flex-1 space-y-2"><Skeleton className="h-3.5" style={{ width: `${38 + ((i * 17) % 30)}%` }} /><Skeleton className="h-3 w-1/4" /></div>
          <Skeleton className="h-5 w-20" />
        </div>
      ))}
    </div>
  );
}
export function CardsSkeleton({ cards = 4 }: { cards?: number }) {
  return <div className="grid gap-4 sm:grid-cols-2">{Array.from({ length: cards }, (_, i) => <div key={i} className="space-y-4 rounded-lg border p-5"><div className="flex gap-3"><Skeleton className="size-10" /><div className="flex-1 space-y-2"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-3 w-4/5" /></div></div><Skeleton className="h-2 w-full" /><Skeleton className="h-9 w-32" /></div>)}</div>;
}
