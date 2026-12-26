import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Logo } from "./logo";

/** One card on a quiet page: signing in, setting up, coming back from Google. */
export function BareFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col bg-sidebar">
      <header className="px-4 py-5 sm:px-8"><Link to="/" aria-label="Jarvis, home" className="inline-block rounded-sm"><Logo /></Link></header>
      <main className="flex flex-1 items-start justify-center px-4 pt-[6vh] pb-16"><div className="w-full max-w-md rounded-2xl border bg-card p-6 shadow-md sm:p-8">{children}</div></main>
    </div>
  );
}
