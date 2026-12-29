import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { ChartBlock } from "@/lib/api";
import { cn } from "@/lib/utils";

const COLORS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)", "var(--chart-6)"];
const PER_CHAR = 6.7; // of the 12px labels, on the wide side
const HEIGHT = 240;
const TOP = 14;
const LOCALE = "en-IN";

const ISO = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}.*)?$/;
const day = (s: string) => new Date(s.length === 10 ? `${s}T00:00` : s.replace(" ", "T"));
const isDay = (s: string) => ISO.test(s) && !Number.isNaN(day(s).getTime());
/** Days are kept as 2026-12-29 and read as 29 Dec 2026. Anything else stays as written. */
export function niceDay(s: string, short = false): string {
  if (!isDay(s)) return s;
  const time = s.length > 10 ? `, ${day(s).toLocaleTimeString(LOCALE, { hour: "numeric", minute: "2-digit" })}` : "";
  return day(s).toLocaleDateString(LOCALE, { day: "numeric", month: "short", ...(short ? {} : { year: "numeric" }) }) + (short ? "" : time);
}

function withUnit(n: number | null, unit: string, compact = false): string {
  if (n === null) return "Not known";
  const text = Math.abs(n).toLocaleString(unit === "$" || unit === "€" || unit === "£" ? "en-US" : LOCALE, compact ? { notation: "compact", maximumFractionDigits: 3 } : { maximumFractionDigits: Math.abs(n) < 1 ? 4 : 2 });
  const sign = n < 0 ? "−" : "";
  return /^[₹$€£¥]$/.test(unit) ? sign + unit + text : unit === "%" ? `${sign}${text}%` : `${sign}${text}${unit && !compact ? ` ${unit}` : ""}`;
}

/** Round numbers that cover the values, about four of them. */
function ticks(low: number, high: number): number[] {
  if (low === high) [low, high] = low === 0 ? [0, 1] : [low - Math.abs(low) * 0.1, high + Math.abs(high) * 0.1];
  const rough = (high - low) / 4;
  const ten = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * ten).find((s) => s >= rough * 0.999)!;
  const out: number[] = [];
  for (let i = Math.floor(low / step + 1e-9); ; i++) {
    out.push(Number((i * step).toPrecision(12)));
    if (i * step >= high - step * 1e-6) return out;
  }
}

/** A bar with a rounded far end and a square foot. */
function bar(x: number, y: number, w: number, h: number, up: boolean): string {
  const r = Math.min(4, w / 2, h);
  return up ? `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z` : `M${x},${y}V${y + h - r}Q${x},${y + h} ${x + r},${y + h}H${x + w - r}Q${x + w},${y + h} ${x + w},${y + h - r}V${y}Z`;
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const seen = new ResizeObserver(([e]) => setWidth(Math.round(e!.contentRect.width)));
    seen.observe(ref.current!);
    return () => seen.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Lines or bars from plain numbers. The same numbers must also be offered as a table: see report-blocks.tsx. */
export function Chart({ block }: { block: ChartBlock }) {
  const { title, labels, series, unit } = block;
  const [ref, width] = useWidth();
  const [on, setOn] = useState<number | null>(null);
  const n = labels.length;
  const dated = labels.every(isDay);
  const longest = Math.max(...labels.map((l) => niceDay(l, dated).length)) * PER_CHAR + 10;
  // Names that don't fit side by side read better down the side.
  const across = block.chart === "bar" && !dated && n <= 40 && width > 0 && longest > (width - 50) / n;
  const pick = (i: number | null) => setOn(i === null ? null : Math.max(0, Math.min(n - 1, i)));
  const key = (e: KeyboardEvent) => {
    const move = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (move) pick(on === null ? (move > 0 ? 0 : n - 1) : on + move);
    else if (e.key === "Home") pick(0);
    else if (e.key === "End") pick(n - 1);
    else if (e.key === "Escape") pick(null);
    else return;
    e.preventDefault();
  };
  const said = on === null ? "" : `${niceDay(labels[on]!)}: ${series.map((s) => `${series.length > 1 ? `${s.name} ` : ""}${withUnit(s.values[on]!, unit)}`).join(", ")}`;

  return (
    <figure className="min-w-0">
      {series.length > 1 && (
        <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {series.map((s, i) => <li key={s.name} className="flex items-center gap-1.5"><span aria-hidden="true" className={cn("shrink-0 rounded-xs", block.chart === "line" ? "h-0.5 w-3.5" : "size-2.5")} style={{ background: COLORS[i] }} />{s.name}</li>)}
        </ul>
      )}
      <div ref={ref} role="img" tabIndex={0} aria-label={`${block.chart === "line" ? "Line" : "Bar"} chart, ${title}. ${n} ${n === 1 ? "point" : "points"}. Use the arrow keys to read them one by one, or show it as a table.`} onKeyDown={key} onBlur={() => pick(null)} onPointerLeave={() => pick(null)} className="relative rounded-sm">
        {width > 0 && (across ? <Across block={block} width={width} on={on} pick={pick} /> : <Upright block={block} width={width} dated={dated} on={on} pick={pick} />)}
      </div>
      <span role="status" className="sr-only">{said}</span>
    </figure>
  );
}

type View = { block: ChartBlock; width: number; on: number | null; pick: (i: number | null) => void };

function Tip({ block, i, x, y, width }: { block: ChartBlock; i: number; x: number; y: number; width: number }) {
  const wide = Math.min(240, width);
  return (
    <div className="pointer-events-none absolute z-10 rounded-md border bg-popover p-2.5 text-xs shadow-md" style={{ width: "max-content", maxWidth: wide, left: x > width / 2 ? undefined : x + 12, right: x > width / 2 ? width - x + 12 : undefined, top: y }}>
      <p className="mb-1 font-medium [overflow-wrap:anywhere]">{niceDay(block.labels[i]!)}</p>
      {block.series.map((s, k) => (
        <p key={s.name} className="flex items-center gap-2 text-muted-foreground"><span aria-hidden="true" className="h-0.5 w-3 shrink-0" style={{ background: COLORS[k] }} /><span className="tnum font-semibold text-foreground">{withUnit(s.values[i]!, block.unit)}</span>{block.series.length > 1 && <span className="truncate">{s.name}</span>}</p>
      ))}
    </div>
  );
}

function Upright({ block, width, dated, on, pick }: View & { dated: boolean }) {
  const { labels, series, unit } = block;
  const n = labels.length;
  const known = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const low = Math.min(...known);
  const high = Math.max(...known);
  const count = series.length;

  const guess = (width - 50) / n;
  const bars = block.chart === "bar" && guess / count >= 3; // thinner than that they would be a blur
  const marks = ticks(bars ? Math.min(0, low) : low, bars ? Math.max(0, high) : high);
  const [bottom, top] = [marks[0]!, marks.at(-1)!];
  const compact = Math.max(Math.abs(bottom), Math.abs(top)) >= 10_000;
  const names = marks.map((m) => withUnit(m, unit.length > 1 ? "" : unit, compact));
  const left = Math.max(...names.map((t) => t.length)) * PER_CHAR + 8;
  const last = series.length === 1 && !bars ? series[0]!.values.reduce<number>((at, v, i) => (v === null ? at : i), -1) : -1;
  const right = 8;
  const inner = Math.max(10, width - left - right);
  const plot = HEIGHT - TOP;
  const y = (v: number) => TOP + ((top - v) / (top - bottom)) * plot;

  // Days that are missing leave a gap as wide as they are long. Bars stand side by side.
  const slot = inner / n;
  const time = dated && !bars && n > 1 ? labels.map((l) => day(l).getTime()) : null;
  const [t0, t1] = time ? [Math.min(...time), Math.max(...time)] : [0, 0];
  const x = (i: number) => left + (bars ? slot * (i + 0.5) : n === 1 ? inner / 2 : time && t1 > t0 ? ((time[i]! - t0) / (t1 - t0)) * inner : (i / (n - 1)) * inner);
  const at = (e: PointerEvent<SVGSVGElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    let best = 0;
    for (let i = 1; i < n; i++) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i;
    pick(best);
  };

  // As many labels as fit, always with the newest one.
  const short = labels.map((l) => niceDay(l, true));
  const shown: number[] = [];
  let edge = Infinity;
  for (let i = n - 1; i >= 0; i--) {
    const w = short[i]!.length * PER_CHAR;
    const mid = Math.min(width - w / 2, Math.max(w / 2, x(i)));
    if (mid + w / 2 + 10 > edge) continue;
    shown.push(i);
    edge = mid - w / 2;
  }

  const thick = Math.min(24, (slot * 0.76 - 2 * (count - 1)) / count);
  const path = (values: (number | null)[]) => {
    let pen = "M";
    let out = "";
    values.forEach((v, i) => { if (v === null) { pen = "M"; return; } out += `${pen}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = "L"; });
    return out;
  };
  const alone = (values: (number | null)[], i: number) => values[i] !== null && (i === 0 || values[i - 1] == null) && (i === n - 1 || values[i + 1] == null);

  return (
    <>
      <svg width={width} height={HEIGHT + 26} aria-hidden="true" className="block touch-pan-y overflow-visible" onPointerMove={at} onPointerDown={at}>
        {marks.map((m, i) => (
          <g key={m}><line x1={left} x2={width} y1={y(m)} y2={y(m)} stroke={m === 0 && bars ? "var(--input)" : "var(--border)"} strokeOpacity={m === 0 && bars ? 0.6 : 1} shapeRendering="crispEdges" /><text x={left - 8} y={y(m) + 4} textAnchor="end" className="tnum fill-muted-foreground text-xs">{names[i]}</text></g>
        ))}
        {shown.map((i) => { const w = short[i]!.length * PER_CHAR; return <text key={i} x={Math.min(width - w / 2, Math.max(w / 2, x(i)))} y={HEIGHT + 20} textAnchor="middle" className="fill-muted-foreground text-xs">{short[i]}</text>; })}
        {on !== null && !bars && <line x1={x(on)} x2={x(on)} y1={TOP} y2={HEIGHT} stroke="var(--input)" shapeRendering="crispEdges" />}
        {series.map((s, k) => bars ? (
          <g key={s.name} fill={COLORS[k]}>
            {s.values.map((v, i) => v !== null && v !== 0 && <path key={i} opacity={on !== null && on !== i ? 0.45 : 1} d={bar(x(i) - (thick * count + 2 * (count - 1)) / 2 + k * (thick + 2), v > 0 ? y(v) : y(0), thick, Math.max(1, Math.abs(y(v) - y(0))), v > 0)} />)}
          </g>
        ) : (
          <g key={s.name}>
            <path d={path(s.values)} fill="none" stroke={COLORS[k]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
            {s.values.map((v, i) => v !== null && (on === i || i === last || alone(s.values, i)) && <circle key={i} cx={x(i)} cy={y(v)} r={4} fill={COLORS[k]} stroke="var(--card)" strokeWidth={2} />)}
          </g>
        ))}
        {last >= 0 && on === null && <text x={Math.min(width, x(last) + 4)} y={Math.max(11, y(series[0]!.values[last]!) - 10)} textAnchor="end" className="fill-foreground text-xs font-semibold" stroke="var(--card)" strokeWidth={4} paintOrder="stroke">{withUnit(series[0]!.values[last]!, unit)}</text>}
      </svg>
      {on !== null && <Tip block={block} i={on} x={x(on)} y={TOP} width={width} />}
    </>
  );
}

/** Bars that grow to the right, for things with long names. */
function Across({ block, width, on, pick }: View) {
  const { labels, series, unit } = block;
  const known = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const [low, high] = [Math.min(0, ...known), Math.max(0, ...known)];
  const room = Math.max(...known.map((v) => withUnit(v, unit).length)) * PER_CHAR + 8;
  const span = Math.max(20, width - room * (low < 0 ? 2 : 1));
  const zero = low < 0 ? room + (-low / (high - low || 1)) * span : 0;
  const px = (v: number) => (Math.abs(v) / (high - low || 1)) * span;
  const thick = series.length > 2 ? 12 : 16;
  return (
    <>
      <ul aria-hidden="true" className="space-y-3">
        {labels.map((l, i) => (
          <li key={i} onPointerMove={() => pick(i)} onPointerDown={() => pick(i)} className={cn("transition-opacity", on !== null && on !== i && "opacity-45")}>
            <p className="mb-1 truncate text-xs text-muted-foreground">{l}</p>
            <svg width={width} height={series.length * (thick + 2)} className="block">
              <line x1={zero} x2={zero} y1={0} y2="100%" stroke="var(--input)" strokeOpacity={0.6} />
              {series.map((s, k) => {
                const v = s.values[i]!;
                const w = v === null ? 0 : px(v);
                const y = k * (thick + 2);
                const r = Math.min(4, w);
                return (
                  <g key={s.name}>
                    {v !== null && v !== 0 && <path fill={COLORS[k]} d={v > 0 ? `M${zero},${y}H${zero + w - r}Q${zero + w},${y} ${zero + w},${y + r}V${y + thick - r}Q${zero + w},${y + thick} ${zero + w - r},${y + thick}H${zero}Z` : `M${zero},${y}H${zero - w + r}Q${zero - w},${y} ${zero - w},${y + r}V${y + thick - r}Q${zero - w},${y + thick} ${zero - w + r},${y + thick}H${zero}Z`} />}
                    <text x={v !== null && v < 0 ? zero - w - 6 : zero + w + 6} y={y + thick / 2 + 4} textAnchor={v !== null && v < 0 ? "end" : "start"} className="tnum fill-foreground text-xs">{withUnit(v, unit)}</text>
                  </g>
                );
              })}
            </svg>
          </li>
        ))}
      </ul>
    </>
  );
}
