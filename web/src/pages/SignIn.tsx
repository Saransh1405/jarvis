import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { authRequest } from "../lib/api";
import { useAuth } from "../lib/auth";

export default function SignIn() {
  const [params] = useSearchParams();
  const [joining, setJoining] = useState(params.get("new") === "1");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const { signIn } = useAuth();
  const navigate = useNavigate();

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!/.+@.+\..+/.test(email)) return setNote("Enter an email address, like you@example.com.");
    if (password.length < 8) return setNote("Use at least 8 characters for your password.");
    setBusy(true);
    setNote("");
    try {
      signIn(await authRequest(joining ? "signup" : "login", email.trim(), password));
      navigate("/now", { replace: true });
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app" style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
      <form className="card page" onSubmit={submit} style={{ width: "100%", maxWidth: 460, padding: 40, display: "flex", flexDirection: "column", gap: 18 }}>
        <h1 style={{ fontSize: 44 }}>{joining ? "Create your account" : "Welcome back"}</h1>
        <p className="muted">Your chats and memory stay private to you.</p>
        <div>
          <label className="lbl" htmlFor="email">Email</label>
          <input id="email" className="field" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label className="lbl" htmlFor="password">Password</label>
          <input
            id="password"
            className="field"
            type="password"
            autoComplete={joining ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        <p role="alert" className="error">{note}</p>
        <button className="btn go" type="submit" disabled={busy} style={{ minHeight: 56, borderRadius: 28 }}>
          {busy ? "One moment…" : joining ? "Create account" : "Sign in"}
        </button>
        <button className="btn quiet" type="button" onClick={() => { setJoining(!joining); setNote(""); }}>
          {joining ? "I already have an account" : "Create an account instead"}
        </button>
        <Link to="/" className="link" style={{ textAlign: "center", lineHeight: "44px" }}>
          Back to the front page
        </Link>
      </form>
    </div>
  );
}
