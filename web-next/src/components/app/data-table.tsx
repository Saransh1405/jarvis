import {
  createPaginatedRowModel, createSortedRowModel, rowPaginationFeature, rowSelectionFeature, rowSortingFeature, sortFn_alphanumeric, sortFn_basic, tableFeatures, useTable,
  type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useEffect, useMemo, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

const features = tableFeatures({
  rowSortingFeature, rowPaginationFeature, rowSelectionFeature,
  sortedRowModel: createSortedRowModel(), paginatedRowModel: createPaginatedRowModel(), sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic },
});
export type Column<T> = {
  id: string; header: string; value: (row: T) => string | number; cell?: (row: T) => ReactNode;
  /** Goes on the header and the cells, such as "max-md:hidden" or "text-right". */
  className?: string;
};
type Props<T> = {
  label: string; rows: T[]; columns: Column<T>[]; rowId: (row: T) => string; rowLabel?: (row: T) => string; sort: { id: string; desc: boolean }; pageSize?: number;
  /** Shown above the table while rows are ticked. Leave out for a table without tick boxes. */
  bulk?: (ids: string[], clear: () => void) => ReactNode;
};

/** Sorting, paging and picking rows, for any list. Give it stable columns (defined outside the component, or memoised). */
export function DataTable<T extends object>({ label, rows, columns, rowId, rowLabel, sort, pageSize = 12, bulk }: Props<T>) {
  const defs = useMemo<ColumnDef<typeof features, T>[]>(() => columns.map((c) => ({ id: c.id, header: c.header, accessorFn: c.value, sortFn: "basic" })), [columns]);
  const table = useTable<typeof features, T>({
    features, columns: defs, data: rows, getRowId: rowId, autoResetPageIndex: false,
    initialState: { sorting: [sort] as SortingState, pagination: { pageIndex: 0, pageSize } },
  });
  const { pagination, sorting, rowSelection } = table.state;
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.min(pagination.pageIndex, pages - 1);
  // Filtering can leave you on a page that no longer exists.
  useEffect(() => { if (pagination.pageIndex > pages - 1) table.setPageIndex(pages - 1); }, [pages, pagination.pageIndex, table]);

  const ids = new Set(rows.map(rowId));
  const picked = Object.keys(rowSelection).filter((id) => rowSelection[id] && ids.has(id));
  const shown = table.getRowModel().rows;
  const pickedHere = shown.filter((r) => rowSelection[r.id]).length;

  const select = (which: string[], on: boolean) =>
    table.setRowSelection((old) => {
      const next = { ...old };
      for (const id of which) if (on) next[id] = true; else delete next[id];
      return next;
    });

  return (
    <div>
      {bulk && picked.length > 0 && (
        <div className="mb-3 flex min-h-12 flex-wrap items-center gap-2 rounded-lg bg-selected px-4 py-1.5 text-selected-foreground" role="status">
          <span className="mr-auto font-medium">{picked.length} selected</span>{bulk(picked, () => table.resetRowSelection(true))}
          <Button size="sm" variant="ghost" className="hover:bg-background/50" onClick={() => table.resetRowSelection(true)}>Clear</Button>
        </div>
      )}
      <div className="overflow-hidden rounded-lg border bg-card">
        <Table aria-label={label}>
          <TableHeader>
            <TableRow className="bg-muted hover:bg-muted">
              {bulk && <TableHead className="w-11 pl-4"><Checkbox aria-label="Select all on this page" checked={pickedHere === 0 ? false : pickedHere === shown.length ? true : "indeterminate"} onCheckedChange={(v) => select(shown.map((r) => r.id), v === true)} /></TableHead>}
              {columns.map((c) => {
                const on = sorting[0]?.id === c.id ? sorting[0] : null;
                return (
                  <TableHead key={c.id} aria-sort={on ? (on.desc ? "descending" : "ascending") : "none"} className={cn("px-2 first:pl-3 last:pr-3", c.className)}>
                    <button onClick={() => table.setSorting([{ id: c.id, desc: on ? !on.desc : false }])} className={cn(c.className?.includes("text-right") && "flex-row-reverse", "group inline-flex h-8 items-center gap-1.5 rounded-sm px-2 font-medium text-muted-foreground hover:text-foreground")}>
                      {c.header}{on ? on.desc ? <ArrowDown className="size-3.5" aria-hidden="true" /> : <ArrowUp className="size-3.5" aria-hidden="true" /> : <ArrowUpDown className="size-3.5 opacity-0 group-hover:opacity-60 group-focus-visible:opacity-60" aria-hidden="true" />}
                    </button>
                  </TableHead>
                );
              })}
            </TableRow>
          </TableHeader>
          <TableBody>
            {shown.map((r) => (
              <TableRow key={r.id} data-state={rowSelection[r.id] ? "selected" : undefined} className="relative hover:bg-muted data-[state=selected]:bg-selected/60">
                {bulk && <TableCell className="w-11 pl-4"><Checkbox className="z-10" aria-label={`Select ${rowLabel?.(r.original) ?? r.id}`} checked={Boolean(rowSelection[r.id])} onCheckedChange={(v) => select([r.id], v === true)} /></TableCell>}
                {columns.map((c) => <TableCell key={c.id} className={cn("px-4 py-3 first:pl-5 last:pr-5", c.className)}>{c.cell ? c.cell(r.original) : c.value(r.original)}</TableCell>)}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {pages > 1 && (
        <nav aria-label={`${label}, pages`} className="mt-3 flex items-center justify-between gap-3">
          <p className="tnum text-muted-foreground">{page * pageSize + 1} to {Math.min((page + 1) * pageSize, rows.length)} of {rows.length}</p>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => table.setPageIndex(page - 1)}>Previous</Button>
            <Button size="sm" variant="outline" disabled={page >= pages - 1} onClick={() => table.setPageIndex(page + 1)}>Next</Button>
          </div>
        </nav>
      )}
    </div>
  );
}
