import { Link } from "react-router-dom";

const STEPS = [
  ["Ask once", "Tell Jarvis what you need in the web app or on Telegram."],
  ["It works in the background", "It reads, plans and remembers, using a big model only where it matters."],
  ["You OK anything risky", "Nothing is saved, sent or booked until you say yes."],
];

export default function Landing() {
  return (
    <div className="app page">
      <header className="header">
        <span className="brand">Jarvis</span>
        <div className="header-end">
          <Link className="btn quiet" to="/signin">
            Sign in
          </Link>
          <Link className="btn go" to="/signin?new=1">
            Get started
          </Link>
        </div>
      </header>
      <main>
        <section style={{ maxWidth: 900, paddingTop: "clamp(12px, 6vw, 72px)" }}>
          <h1 style={{ fontSize: "clamp(48px, 8vw, 104px)" }}>Errands done. You barely noticed.</h1>
          <p className="lead" style={{ fontSize: 21 }}>
            Jarvis reminds you, remembers what matters, and briefs you every morning. It asks before anything risky, and
            shows you exactly what each answer cost.
          </p>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 32 }}>
            <Link className="btn go" to="/signin?new=1" style={{ minHeight: 56, borderRadius: 28 }}>
              Create your account
            </Link>
            <Link className="btn quiet" to="/signin" style={{ minHeight: 56, borderRadius: 28 }}>
              I already have one
            </Link>
          </div>
        </section>
        <section className="grid mt" style={{ marginTop: 72 }}>
          {STEPS.map(([title, text], i) => (
            <div key={title} className="card">
              <span style={{ fontFamily: "var(--display)", fontSize: 40, color: "var(--blue)", fontWeight: 600 }}>{i + 1}</span>
              <h2 style={{ marginTop: 6 }}>{title}</h2>
              <p className="muted" style={{ marginTop: 6 }}>{text}</p>
            </div>
          ))}
        </section>
        <footer className="mt muted small" style={{ marginTop: 56 }}>
          Jarvis is in an early beta.
        </footer>
      </main>
    </div>
  );
}
