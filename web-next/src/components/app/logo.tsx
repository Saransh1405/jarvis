import { cn } from "@/lib/utils";

/** The dot is the brand's promise: it lights up only when Jarvis needs you. */
export function Logo({ needsYou = false, wordmark = true, className }: { needsYou?: boolean; wordmark?: boolean; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 text-lg font-bold tracking-[-0.02em]", className)}>
      <svg viewBox="0 0 512 512" className="size-7 shrink-0" aria-hidden="true">
        <rect width="512" height="512" rx="128" className="fill-primary" />
        <path d="M160 152h96c70 0 120 46 120 104s-50 104-120 104h-40v-62h36c34 0 58-18 58-42s-24-42-58-42h-92z" className="fill-primary-foreground" />
        <circle cx="168" cy="330" r="34" className={cn("transition-[fill] duration-500", needsYou ? "fill-attention" : "fill-primary-foreground")} />
      </svg>
      {wordmark && "Jarvis"}
    </span>
  );
}
