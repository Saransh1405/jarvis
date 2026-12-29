import { ChartLine, MessageSquare, Play, Table2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { ButtonBlock, ChartBlock, ReportBlock } from "@/lib/api";
import { num } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Chart, niceDay } from "./chart";
import { inline, RichText } from "./rich-text";

const NUMBER = /^[-−+]?\s?[₹$€£¥]?\s?[-−+]?[\d,.]*\d\s?(?:%|[a-z]{1,3})?$/i;

/** Long ones scroll in place, with their headings kept in view. */
function Grid({ label, columns, rows }: { label: string; columns: string[]; rows: string[][] }) {
  const right = columns.map((_, c) => rows.some((r) => r[c]) && rows.every((r) => !r[c] || NUMBER.test(r[c]!)));
  return (
    <div className="max-h-[30rem] overflow-auto rounded-lg border bg-card [&_[data-slot=table-container]]:overflow-visible" tabIndex={0} role="region" aria-label={label}>
      <Table>
        <TableHeader className="sticky top-0 z-10 bg-muted"><TableRow className="hover:bg-transparent">{columns.map((h, i) => <TableHead key={i} className={cn("px-3", right[i] && "text-right")}>{h}</TableHead>)}</TableRow></TableHeader>
        <TableBody>
          {rows.map((r, i) => <TableRow key={i}>{columns.map((_, c) => <TableCell key={c} className={cn("px-3 align-top whitespace-normal", right[c] ? "tnum text-right" : "min-w-28 [overflow-wrap:anywhere]")}>{inline(niceDay(r[c] ?? ""))}</TableCell>)}</TableRow>)}
          {rows.length === 0 && <TableRow><TableCell colSpan={columns.length} className="px-3 text-muted-foreground">Nothing here yet.</TableCell></TableRow>}
        </TableBody>
      </Table>
    </div>
  );
}

function Titled({ title, tools, children }: { title: string; tools?: ReactNode; children: ReactNode }) {
  return <section aria-label={title}><div className="mb-3 flex items-start justify-between gap-3"><h3 className="min-w-0 pt-1 text-base font-semibold [overflow-wrap:anywhere]">{title}</h3><div className="flex shrink-0 gap-1">{tools}</div></div>{children}</section>;
}

function ChartCard({ block, tools }: { block: ChartBlock; tools?: ReactNode }) {
  const [table, setTable] = useState(false);
  return (
    <div className="rounded-xl border bg-card p-4 sm:p-5">
      <Titled title={block.title} tools={<>{tools}<Button size="icon-sm" variant="ghost" className="text-muted-foreground" aria-label={`Show “${block.title}” as a ${table ? "chart" : "table"}`} title={`Show as a ${table ? "chart" : "table"}`} onClick={() => setTable(!table)}>{table ? <ChartLine /> : <Table2 />}</Button></>}>
        {table ? <Grid label={block.title} columns={["", ...block.series.map((s) => (block.unit ? `${s.name} (${block.unit})` : s.name))]} rows={block.labels.map((l, i) => [l, ...block.series.map((s) => (s.values[i] == null ? "" : num(s.values[i]!)))])} /> : <Chart block={block} />}
      </Titled>
    </div>
  );
}

type Props = {
  blocks: ReportBlock[];
  /** Runs a button's skill. Without it the buttons are left out, as on a shared page. */
  press?: (b: ButtonBlock) => void; pressing?: string;
  /** Starts a comment about a chart or table. */
  comment?: (title: string) => void;
};

/** What a report is made of. It is only data: nothing in it can add code, pictures or styles to the page. */
export function ReportBlocks({ blocks, press, pressing, comment }: Props) {
  const out: ReactNode[] = [];
  for (let i = 0; i < blocks.length; i++) {
    const b = blocks[i]!;
    const tools = "title" in b && comment && <Button size="icon-sm" variant="ghost" className="text-muted-foreground" aria-label={`Comment on “${b.title}”`} title="Comment on this" onClick={() => comment(b.title)}><MessageSquare /></Button>;
    if (b.type === "heading") out.push(<h2 key={i} className="pt-4 text-lg font-semibold tracking-[-0.012em] first:pt-0">{b.text}</h2>);
    else if (b.type === "text") out.push(<RichText key={i} text={b.text} className="max-w-[72ch] text-base" />);
    else if (b.type === "numbers") out.push(
      <dl key={i} className="grid grid-cols-[repeat(auto-fit,minmax(9.5rem,1fr))] gap-3">
        {b.items.map((n, k) => <div key={k} className="rounded-xl border bg-card p-4"><dt className="text-muted-foreground">{n.label}</dt><dd className="mt-1 text-2xl font-semibold tracking-[-0.022em] [overflow-wrap:anywhere]">{n.value}</dd>{n.note && <dd className="mt-0.5 text-xs text-muted-foreground">{n.note}</dd>}</div>)}
      </dl>,
    );
    else if (b.type === "chart") out.push(<ChartCard key={`${i}${b.title}`} block={b} tools={tools} />);
    else if (b.type === "table") out.push(<Titled key={i} title={b.title} tools={tools}><Grid label={b.title} columns={b.columns} rows={b.rows} /></Titled>);
    else if (press) {
      const group: ButtonBlock[] = [];
      for (; blocks[i]?.type === "button"; i++) group.push(blocks[i] as ButtonBlock);
      i--;
      out.push(
        <ul key={`b${i}`} className="flex flex-wrap gap-x-5 gap-y-4">
          {/* The bot wrote the label, so the skill it really runs is always named. */}
          {group.map((g, k) => <li key={k} className="max-w-full"><Button disabled={pressing === g.skill_id} onClick={() => press(g)}><Play /><span className="truncate">{g.label}</span></Button><p className="mt-1 max-w-64 text-xs text-muted-foreground">Runs the skill “{g.skill}”</p></li>)}
        </ul>,
      );
    }
  }
  return <div className="space-y-6">{out}</div>;
}
