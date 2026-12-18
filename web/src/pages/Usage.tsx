import { useState } from "react";
import { Bar as RBar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fetchSettings, fetchUsage } from "../lib/api";
import { compact, inr, num, stepName } from "../lib/format";
import { useLoad } from "../lib/hooks";
import { Bar, ErrorNote, Loading } from "../components/ui";
import { DEFAULT_BUDGET } from "./Home";

// Validated together (CVD-safe, 3:1 on white): fresh prompt, cached prompt, reply.
const SERIES = [
  { key: "fresh", label: "New prompt tokens", color: "#2038d6" },
  { key: "cached", label: "Cached prompt tokens", color: "#1a9a8a" },
  { key: "output", label: "Reply tokens", color: "#e0663f" },
] as const;

const RANGES = [7, 14, 30] as const;

export default function Usage() {
  const [range, setRange] = useState<number>(14);
  const [table, setTable] = useState(false);
  const { data, error, loading, reload } = useLoad(
    async () => ({ usage: await fetchUsage(range), settings: await fetchSettings() }),
    [range],
  );

  const u = data?.usage;
  const budget = Number(data?.settings.feature_flags?.daily_token_budget) || DEFAULT_BUDGET;
  const rows =
    u?.days.map((d) => ({
      day: new Date(d.date + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }),
      fresh: Math.max(0, d.input_tokens - d.cached_tokens),
      cached: d.cached_tokens,
      output: d.output_tokens,
      cost: d.cost_usd,
      calls: d.calls,
    })) ?? [];
  const today = u ? u.today.input_tokens + u.today.output_tokens : 0;
  const total = u ? u.total.input_tokens + u.total.output_tokens : 0;
  const cachedShare = u && u.total.input_tokens ? Math.round((u.total.cached_tokens / u.total.input_tokens) * 100) : 0;
  const topStep = Math.max(1, ...(u?.by_step.map((s) => s.tokens) ?? [1]));

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>What I’ve used</h1>
          <p className="lead">Every model call is counted. Costs are shown in rupees at about ₹88 to the dollar.</p>
        </div>
        <div className="seg" role="group" aria-label="Time range">
          {RANGES.map((r) => (
            <button key={r} aria-pressed={range === r} onClick={() => setRange(r)}>
              {r} days
            </button>
          ))}
        </div>
      </div>

      {loading && !u && <Loading />}
      <ErrorNote text={error} retry={reload} />

      {u && (
        <>
          <div className="grid mt">
            <section className="card blue">
              <h2>Today</h2>
              <p style={{ fontFamily: "var(--display)", fontSize: 46, lineHeight: 1.05, fontWeight: 600, margin: "14px 0 4px" }}>
                {compact(today)}
              </p>
              <p className="muted" style={{ marginBottom: 12 }}>
                tokens, {inr(u.today.cost_usd)}. Budget {compact(budget)} a day.
              </p>
              <Bar value={today} max={budget} color={today >= budget * 0.8 ? "#ff7a59" : "#fff"} />
            </section>
            <section className="card">
              <h2>Last {range} days</h2>
              <p style={{ fontFamily: "var(--display)", fontSize: 46, lineHeight: 1.05, fontWeight: 600, margin: "14px 0 4px" }}>
                {inr(u.total.cost_usd)}
              </p>
              <p className="muted">
                {compact(total)} tokens over {num(u.total.calls)} model calls
              </p>
            </section>
            <section className="card">
              <h2>Reused from cache</h2>
              <p style={{ fontFamily: "var(--display)", fontSize: 46, lineHeight: 1.05, fontWeight: 600, margin: "14px 0 4px" }}>
                {cachedShare}%
              </p>
              <p className="muted">of prompt tokens were cached, which costs less.</p>
            </section>
          </div>

          <section className="card mt">
            <div className="between" style={{ alignItems: "center", marginBottom: 12 }}>
              <h2>Tokens each day</h2>
              <button className="link" onClick={() => setTable(!table)} aria-expanded={table}>
                {table ? "Show chart" : "Show as a table"}
              </button>
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 20px", marginBottom: 14 }} aria-hidden={table}>
              {SERIES.map((s) => (
                <span key={s.key} className="small" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <i style={{ width: 12, height: 12, borderRadius: 4, background: s.color }} />
                  {s.label}
                </span>
              ))}
            </div>
            {total === 0 && <p className="muted">No model calls yet in this range. Chat with Jarvis and come back.</p>}
            {total > 0 && !table && (
              <div style={{ height: 300 }}>
                <ResponsiveContainer>
                  <BarChart data={rows} margin={{ top: 4, right: 4, left: 0, bottom: 0 }} barCategoryGap="22%">
                    <CartesianGrid vertical={false} stroke="#e9eef8" />
                    <XAxis dataKey="day" tickLine={false} axisLine={false} tick={{ fill: "#55607e", fontSize: 13 }} interval="preserveStartEnd" minTickGap={18} />
                    <YAxis tickLine={false} axisLine={false} tick={{ fill: "#55607e", fontSize: 13 }} tickFormatter={compact} width={52} />
                    <Tooltip
                      cursor={{ fill: "rgba(32,56,214,.06)" }}
                      contentStyle={{ borderRadius: 16, border: 0, boxShadow: "0 16px 40px rgba(32,56,120,.18)" }}
                      itemStyle={{ color: "#141d38" }}
                      formatter={(v: number, name: string) => [num(v), SERIES.find((s) => s.key === name)?.label ?? name]}
                      labelFormatter={(l, p) => `${l}, ${inr((p?.[0]?.payload as { cost?: number })?.cost ?? 0)}`}
                    />
                    {SERIES.map((s, i) => (
                      <RBar
                        key={s.key}
                        dataKey={s.key}
                        stackId="t"
                        fill={s.color}
                        stroke="#fff"
                        strokeWidth={1}
                        radius={i === SERIES.length - 1 ? [4, 4, 0, 0] : 0}
                        isAnimationActive={false}
                      />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
            {total > 0 && table && (
              <div style={{ overflowX: "auto" }}>
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Day</th>
                      {SERIES.map((s) => (
                        <th key={s.key} scope="col" className="r">{s.label}</th>
                      ))}
                      <th scope="col" className="r">Calls</th>
                      <th scope="col" className="r">Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.day}>
                        <th scope="row">{r.day}</th>
                        <td className="r">{num(r.fresh)}</td>
                        <td className="r">{num(r.cached)}</td>
                        <td className="r">{num(r.output)}</td>
                        <td className="r">{num(r.calls)}</td>
                        <td className="r">{inr(r.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card mt">
            <h2 style={{ marginBottom: 8 }}>Where the tokens went</h2>
            {u.by_step.length === 0 && <p className="muted">Nothing to show yet.</p>}
            {u.by_step.map((s) => (
              <div key={s.step_type} className="list-row" style={{ flexWrap: "wrap" }}>
                <span style={{ flex: "1 1 200px" }}>{stepName(s.step_type)}</span>
                <div style={{ flex: "2 1 240px" }}>
                  <Bar value={s.tokens} max={topStep} />
                </div>
                <span className="small" style={{ flex: "none", marginLeft: "auto", minWidth: 120, textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
                  {compact(s.tokens)} · {inr(s.cost_usd)}
                </span>
              </div>
            ))}
            {u.unpriced_calls > 0 && (
              <p className="muted small" style={{ marginTop: 12 }}>
                {u.unpriced_calls} call{u.unpriced_calls === 1 ? "" : "s"} used a model with no price on file, so their cost isn’t included.
              </p>
            )}
          </section>
        </>
      )}
    </main>
  );
}
