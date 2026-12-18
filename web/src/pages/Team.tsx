import { useState } from "react";
import { PreviewNote } from "../components/ui";

const PEOPLE = [["You", "Admin", "Jarvis", "₹310"], ["Nisha", "Member", "Launch Bot", "₹980"], ["Meera", "Member", "Inbox Bot", "₹260"], ["Rahul", "Member", "None", "₹120"]];
const AUDIT = [
  ["Today, 6:42 pm", "Launch Bot", "Rahul", "Saved the launch email as a draft"],
  ["Today, 5:10 pm", "Jarvis", "You", "Booked 2 train seats, ₹2,340"],
  ["Today, 2:03 pm", "Inbox Bot", "Meera", "Archived 412 promotional emails"],
  ["Yesterday", "Launch Bot", "You", "Moved ownership from Kabir to Nisha"],
];
const MEMORY = ["Launches go out on Thursdays at 11:00 am.", "Rahul reviews anything customers will read.", "Vendor contracts live in the Legal folder in Drive."];

type Msg = { who: string; color: string; text: string; bot?: boolean; offer?: boolean };

export default function Team() {
  const [feed, setFeed] = useState<"" | "take" | "leave">("");
  const [invited, setInvited] = useState(false);

  const msgs: Msg[] = [
    { who: "Nisha", color: "#e0663f", text: "Shelf cards are signed off. We still need the launch email by Tuesday." },
    { who: "Rahul", color: "#1a9a8a", text: "I can review it Monday morning." },
    { who: "Launch Bot", color: "#2038d6", bot: true, offer: !feed, text: "I can draft the launch email from the brief and Nisha’s notes. Want me to take it?" },
    ...(feed === "take" ? [{ who: "Launch Bot", color: "#2038d6", bot: true, text: "On it. I’ll post the draft here by Monday 10:00 am for Rahul." }] : []),
    ...(feed === "leave" ? [{ who: "Launch Bot", color: "#2038d6", bot: true, text: "Okay, I’ll leave it. I’ll remind the channel on Monday." }] : []),
  ];
  const due = [
    ["Mon", "Vendor contract renewal", "Nisha is on it"],
    ["Tue", "Launch email", feed === "take" ? "Launch Bot is drafting" : "Nobody has taken it yet"],
    ["Fri", "Q1 budget to finance", "Draft in Files"],
  ];

  return (
    <main className="page">
      <div className="between">
        <div>
          <h1>Product team</h1>
          <p className="lead">4 people and 3 bots. Everyone here can give work to the team’s bots.</p>
        </div>
        <button className="btn quiet" onClick={() => setInvited(true)} disabled={invited}>{invited ? "Invite sent" : "Invite someone"}</button>
      </div>
      <PreviewNote what="Teams" />

      <div className="row mt">
        <section className="card" style={{ flex: "1.5 1 480px", padding: 0, overflow: "hidden" }}>
          <div className="between" style={{ padding: "22px 28px", borderBottom: "1px solid var(--line)", alignItems: "center" }}>
            <h2>#launch in Slack</h2>
            <span className="muted small">Launch Bot is following</span>
          </div>
          <div style={{ padding: "10px 28px 24px" }}>
            {msgs.map((m, i) => (
              <div key={i} className="page" style={{ display: "grid", gridTemplateColumns: "40px minmax(0, 1fr)", gap: 12, padding: "12px 0" }}>
                <span className="avatar" aria-hidden="true" style={{ width: 40, height: 40, borderRadius: m.bot ? "14px 14px 14px 4px" : "50%", background: m.color }}>{m.who[0]}</span>
                <div>
                  <strong style={{ fontWeight: 600 }}>{m.who}</strong>
                  <p>{m.text}</p>
                  {m.offer && (
                    <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                      <button className="btn go" onClick={() => setFeed("take")}>Take it</button>
                      <button className="btn quiet" onClick={() => setFeed("leave")}>Leave it</button>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
        <section className="card" style={{ flex: "1 1 320px" }}>
          <h2 style={{ marginBottom: 8 }}>Deadlines I’m watching</h2>
          {due.map(([d, what, st]) => (
            <div key={what} className="list-row" style={{ alignItems: "flex-start" }}>
              <strong style={{ width: 52, fontFamily: "var(--display)", fontSize: 20, fontWeight: 600 }}>{d}</strong>
              <div>
                <span style={{ display: "block", fontWeight: 600 }}>{what}</span>
                <span className="muted small">{st}</span>
              </div>
            </div>
          ))}
          <h2 style={{ margin: "22px 0 8px" }}>Team memory</h2>
          {MEMORY.map((t) => (
            <p key={t} style={{ padding: "8px 0 8px 14px", borderLeft: "3px solid #cfd8ee", marginBottom: 6 }}>{t}</p>
          ))}
        </section>
      </div>

      <section className="card mt" style={{ overflowX: "auto" }}>
        <h2 style={{ marginBottom: 8 }}>People</h2>
        <table className="table">
          <thead><tr><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Bots they own</th><th scope="col" className="r">Spent this month</th></tr></thead>
          <tbody>{PEOPLE.map((p) => <tr key={p[0]}><th scope="row">{p[0]}</th><td>{p[1]}</td><td>{p[2]}</td><td className="r">{p[3]}</td></tr>)}</tbody>
        </table>
      </section>

      <section className="card mt" style={{ overflowX: "auto" }}>
        <div className="between" style={{ alignItems: "baseline", marginBottom: 8 }}>
          <h2>Audit log</h2>
          <span className="muted small">Kept for 1 year</span>
        </div>
        <table className="table">
          <thead><tr><th scope="col">When</th><th scope="col">Bot</th><th scope="col">Approved by</th><th scope="col">What happened</th></tr></thead>
          <tbody>{AUDIT.map((a) => <tr key={a[0] + a[3]}><td>{a[0]}</td><td>{a[1]}</td><td>{a[2]}</td><td>{a[3]}</td></tr>)}</tbody>
        </table>
      </section>
    </main>
  );
}
