import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Chip, PreviewNote } from "../components/ui";
import { fetchBots } from "../lib/api";
import { useLoad } from "../lib/hooks";

const TRAINS = [
  ["Coast Express", "8:10 pm to 7:05 am", "42 sleeper left", "₹1,170"],
  ["Konkan Night Mail", "10:40 pm to 10:15 am", "6 sleeper left", "₹1,090"],
  ["Goa Link", "6:00 am to 6:30 pm", "Waitlist", "₹980"],
  ["Hampi Shuttle", "2:15 pm to 4:50 am", "18 sleeper left", "₹1,240"],
];
const LOG = [
  ["5:02 pm", "Opened the train booking site in my browser"],
  ["5:03 pm", "Searched Bangalore to Madgaon for Fri 13 March"],
  ["5:03 pm", "Read 4 trains. Skipped the waitlisted one"],
  ["5:04 pm", "Picked Coast Express: arrives early, seats free, you prefer sleeper"],
  ["5:04 pm", "Filled in both passengers from memory"],
  ["5:05 pm", "Stopped before paying. Asked you"],
];
const CURSOR = [[60, 60], [120, 158], [150, 210], [300, 112], [470, 112], [470, 112], [470, 112]];

export default function Computer() {
  const { id } = useParams();
  const { data: bots } = useLoad(() => fetchBots().catch(() => []));
  const bot = bots?.find((b) => b.id === id) ?? bots?.[0] ?? { name: "Jarvis" };
  const [step, setStep] = useState(0);
  const [control, setControl] = useState(false);
  const [tab, setTab] = useState<"browser" | "term" | "files">("browser");
  const [answer, setAnswer] = useState<"" | "yes" | "no">("");

  useEffect(() => {
    if (control || step >= 6) return;
    const t = setTimeout(() => setStep((s) => s + 1), 2200);
    return () => clearTimeout(t);
  }, [step, control]);

  const asking = step >= 6 && !answer && !control;
  const status = control ? "You’re in control" : asking ? "Waiting for you" : answer ? "Done" : "Working";
  const tone = control ? "wait" : asking ? "wait" : answer ? "done" : "run";
  const [cx, cy] = CURSOR[Math.min(step, 6)];
  const log = [
    ...LOG.slice(0, Math.max(1, step)),
    ...(answer === "yes" ? [["5:06 pm", "You said yes. Booked. PNR 482 113 9076"]] : answer === "no" ? [["5:06 pm", "You said not now. Nothing was booked"]] : []),
  ].reverse();

  return (
    <main className="page">
      <Link to="/bots" className="btn quiet" style={{ marginBottom: 20 }}>All bots</Link>
      <div className="between">
        <div>
          <h1 style={{ fontSize: "clamp(36px, 4.4vw, 56px)" }}>{bot.name}’s computer</h1>
          <p className="lead" style={{ marginTop: 10 }}>Working on: plan the Goa trip</p>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <Chip tone={tone}>{status}</Chip>
          <button className={control ? "btn go" : "btn quiet"} aria-pressed={control} onClick={() => setControl(!control)}>
            {control ? "Hand back to " + bot.name : "Take control"}
          </button>
        </div>
      </div>
      <PreviewNote what="The cloud computer" />

      <div className="row mt">
        <section className="card" style={{ flex: "2 1 560px", padding: 0, overflow: "hidden" }}>
          <div className="seg" role="group" aria-label="View" style={{ padding: "12px 12px 0" }}>
            {(["browser", "term", "files"] as const).map((k) => (
              <button key={k} aria-pressed={tab === k} onClick={() => setTab(k)}>
                {{ browser: "Browser", term: "Terminal", files: "Files" }[k]}
              </button>
            ))}
          </div>
          {tab === "browser" && (
            <div className="browser">
              <div className="browser-bar">
                <span aria-hidden="true" style={{ display: "flex", gap: 6 }}>
                  {[0, 1, 2].map((i) => <i key={i} style={{ width: 11, height: 11, borderRadius: "50%", background: "#c3cde6" }} />)}
                </span>
                <span className="browser-url">{step === 0 ? "trains.example.in" : "trains.example.in/search?from=SBC&to=MAO&date=13-03"}</span>
              </div>
              <div style={{ position: "relative", minHeight: 420, padding: 22, background: "#fff", overflow: "hidden" }}>
                {step < 2 ? (
                  <div className="page">
                    <p style={{ fontFamily: "var(--display)", fontSize: 26, fontWeight: 600 }}>Book train tickets</p>
                    <div style={{ marginTop: 18, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 12 }}>
                      {["From", "To", "Date"].map((x) => <span key={x} className="field" style={{ display: "flex", alignItems: "center" }}>{x}</span>)}
                    </div>
                    <span className="btn go" style={{ marginTop: 16 }}>Search trains</span>
                  </div>
                ) : (
                  <div className="page">
                    <p style={{ fontWeight: 600 }}>Bangalore to Madgaon, Fri 13 March</p>
                    <div style={{ marginTop: 12, display: "grid", gap: 8 }}>
                      {TRAINS.map((r, i) => (
                        <div key={r[0]} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(118px, 1fr))", gap: "4px 10px", alignItems: "center", padding: "12px 14px", borderRadius: 12, fontSize: 15, background: i === 0 && step >= 4 ? "var(--blue-soft)" : "#f4f6fb", outline: i === 0 && step >= 4 ? "2px solid var(--blue)" : "none", transition: "background .3s" }}>
                          <strong style={{ fontWeight: 600 }}>{r[0]}</strong><span>{r[1]}</span><span className="muted">{r[2]}</span><span>{r[3]}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                <svg className="cursor" aria-hidden="true" width="26" height="26" viewBox="0 0 26 26" style={{ left: cx, top: cy }}>
                  <path d="M3 2 22 12l-8 2.5L10 23Z" fill="#141d38" stroke="#fff" strokeWidth="1.6" strokeLinejoin="round" />
                </svg>
                {control && (
                  <div className="page" style={{ position: "absolute", left: 12, right: 12, top: 12, padding: "12px 16px", borderRadius: 14, background: "var(--ink)", color: "#fff" }}>
                    You’re in control. {bot.name} is paused and doesn’t see what you type, including passwords.
                  </div>
                )}
              </div>
            </div>
          )}
          {tab === "term" && (
            <div className="term">{`$ python fares.py --from SBC --to MAO
reading 4 trains...
Coast Express    ₹1,170  42 left
Konkan Night     ₹1,090   6 left
Goa Link         ₹980   waitlist
Hampi Shuttle    ₹1,240  18 left
best: Coast Express (arrives 7:05 am)
$ `}</div>
          )}
          {tab === "files" && (
            <div style={{ margin: 12, minHeight: 400 }}>
              {[["goa-plan.md", "Written 2 minutes ago"], ["fares.py", "A small script I wrote to compare fares"], ["trains.csv", "4 rows"]].map(([n, note]) => (
                <div key={n} className="list-row" style={{ padding: "14px 8px" }}>
                  <strong style={{ fontWeight: 600, flex: 1 }}>{n}</strong>
                  <span className="muted small">{note}</span>
                </div>
              ))}
            </div>
          )}
        </section>

        <aside style={{ flex: "1 1 320px", display: "flex", flexDirection: "column", gap: 24, minWidth: 0 }}>
          {asking && (
            <section className="card alert page">
              <h2>Book 2 sleeper seats?</h2>
              <p style={{ margin: "6px 0 14px" }}>Coast Express, Fri 13 March, 8:10 pm. ₹2,340 for two. Free cancellation until 11 March.</p>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                <button className="btn go" onClick={() => setAnswer("yes")}>Book seats</button>
                <button className="btn quiet" onClick={() => setAnswer("no")}>Not now</button>
              </div>
            </section>
          )}
          <section className="card">
            <h2 style={{ marginBottom: 10 }}>What it’s doing</h2>
            {log.map(([at, text], i) => (
              <div key={at + text + i} className="page" style={{ display: "grid", gridTemplateColumns: "66px minmax(0, 1fr)", gap: 10, padding: "8px 0" }}>
                <span className="muted small">{at}</span>
                <span>{text}</span>
              </div>
            ))}
          </section>
        </aside>
      </div>
    </main>
  );
}
