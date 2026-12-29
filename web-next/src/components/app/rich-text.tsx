import type { ReactNode } from "react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

const site = (url: string) => {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.hostname.replace(/^www\./, "") : "";
  } catch {
    return "";
  }
};

/** Bold and links in one line. */
export function inline(text: string): ReactNode[] {
  return text.split(/(\*\*.+?\*\*|\[[^\]]+\]\([^)\s]+\))/g).map((part, i) => {
    if (part.startsWith("**")) return <strong key={i} className="font-semibold">{part.slice(2, -2)}</strong>;
    const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(part);
    if (!link) return part;
    const [, name, url] = link;
    // The real site is always shown: a named link in something Jarvis read could point anywhere.
    return site(url!) ? (
      <span key={i}>
        <a href={url} target="_blank" rel="noopener noreferrer" className="font-medium text-link underline underline-offset-3 hover:no-underline">{name}</a>
        <span className="text-muted-foreground"> ({site(url!)})</span>
      </span>
    ) : name;
  });
}

const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

/** Headings, lists, tables, bold and links. Anything else is shown as written. */
export function RichText({ text, className }: { text: string; className?: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; start?: number; items: ReactNode[] } | null = null;
  const flush = () => {
    if (!list) return;
    const Tag = list.ordered ? "ol" : "ul";
    blocks.push(<Tag key={blocks.length} start={list.start} className={cn("space-y-1.5 pl-5 marker:text-muted-foreground", list.ordered ? "list-decimal" : "list-disc")}>{list.items.map((x, i) => <li key={i} className="pl-1">{x}</li>)}</Tag>);
    list = null;
  };
  const lines = text.split("\n");
  for (let n = 0; n < lines.length; n++) {
    const line = lines[n]!;
    if (line.includes("|") && /^\s*\|?\s*:?-{2,}[\s|:-]*$/.test(lines[n + 1] ?? "")) {
      flush();
      const head = cells(line);
      const rows: string[][] = [];
      for (n += 2; lines[n]?.includes("|"); n++) rows.push(cells(lines[n]!));
      n--;
      blocks.push(
        <div key={blocks.length} className="overflow-x-auto rounded-lg border"><Table><TableHeader><TableRow className="bg-muted hover:bg-muted">{head.map((h, i) => <TableHead key={i} className="px-3">{inline(h)}</TableHead>)}</TableRow></TableHeader>
          <TableBody>{rows.map((r, i) => <TableRow key={i}>{head.map((_, c) => <TableCell key={c} className="px-3 whitespace-normal">{inline(r[c] ?? "")}</TableCell>)}</TableRow>)}</TableBody></Table></div>,
      );
      continue;
    }
    const item = /^\s*(?:[-*•]|(\d+)[.)])\s+(.+)$/.exec(line);
    if (item) {
      const ordered = Boolean(item[1]);
      if (list && list.ordered !== ordered) flush();
      list ??= { ordered, start: ordered ? Number(item[1]) : undefined, items: [] };
      list.items.push(inline(item[2]!));
      continue;
    }
    if (!line.trim()) continue;
    flush();
    const heading = /^#{1,6}\s+(.+)$/.exec(line);
    blocks.push(heading ? <h3 key={blocks.length} className="pt-2 text-base font-semibold first:pt-0">{inline(heading[1]!.replace(/\*\*/g, ""))}</h3> : <p key={blocks.length}>{inline(line)}</p>);
  }
  flush();
  return <div className={cn("space-y-3 [overflow-wrap:anywhere]", className)}>{blocks}</div>;
}
