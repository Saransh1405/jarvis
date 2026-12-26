import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { BotInputs, COLORS, Rules } from "../components/BotInputs";
import { ScheduleFields } from "../components/Schedule";
import { Loading } from "../components/ui";
import { buildBot, draftBot, fetchBots, PlanLimitError, UnauthorizedError, type Bot, type BotSetup, type RoutineSetup } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useLoad } from "../lib/hooks";

const IDEAS = [
  "Every weekday at 9:30, tell me what matters in the Indian stock market. Skip market holidays.",
  "Every Monday, find what my rival launched last week and suggest three posts for my business.",
  "Help me practise Spanish and correct my mistakes gently.",
];
const MAX_ROUTINES = 3;
const BLANK: BotSetup = { name: "", job: "", daily_limit_inr: 50, run_limit_inr: 10, rules: [], routines: [], limits: [], setup: [] };

type Problem = { text: string; plan: boolean } | null;

export default function NewBot() {
  const { signOut } = useAuth();
  const { data: bots } = useLoad(fetchBots);
  const [description, setDescription] = useState("");
  const [questions, setQuestions] = useState<string[]>([]);
  const [answers, setAnswers] = useState<string[]>([]);
  const [refusal, setRefusal] = useState<{ cannot: string; instead: string } | null>(null);
  const [setup, setSetup] = useState<BotSetup | null>(null);
  const [made, setMade] = useState<{ bot: Bot; routines: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await work();
    } catch (e) {
      if (e instanceof UnauthorizedError) signOut();
      else setProblem({ text: e instanceof Error ? e.message : "That didn’t work.", plan: e instanceof PlanLimitError });
    } finally {
      setBusy(false);
    }
  }

  const draft = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      setRefusal(null);
      const d = await draftBot(description.trim(), questions.map((question, i) => ({ question, answer: (answers[i] ?? "").trim() })));
      if (d.bot) setSetup(d.bot);
      else if (d.questions.length) {
        setQuestions(d.questions);
        setAnswers(d.questions.map(() => ""));
      } else setRefusal(d);
    });
  };

  const describe = (text: string) => {
    setDescription(text);
    setQuestions([]); // they were about the old words
    setRefusal(null);
  };

  if (made) {
    const link = `?bot=${encodeURIComponent(made.bot.id)}`;
    return (
      <main className="page" style={{ maxWidth: 760, margin: "0 auto" }}>
        <h1>{made.bot.name} is ready</h1>
        <p className="lead">{made.routines ? "Its routine is saved but switched off. Run it once in Skills, and turn it on when you like the result." : "Chat with it, or give it a task."}</p>
        <div className="mt" style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {made.routines > 0 && <Link to="/skills" className="btn go">Try it in Skills</Link>}
          <Link to={`/chat${link}`} className={made.routines ? "btn quiet" : "btn go"}>Chat</Link>
          <Link to="/bots" className="btn quiet">All bots</Link>
        </div>
      </main>
    );
  }

  const why = problem && (
    <p role="alert" className="error">
      {problem.text} {problem.plan && <Link to="/settings/plans">See plans</Link>}
    </p>
  );

  if (setup) {
    return (
      <Review
        start={setup}
        color={COLORS[Math.max(0, (bots?.length ?? 1) - 1) % COLORS.length]!}
        busy={busy}
        problem={why}
        onBack={() => { setSetup(null); setProblem(null); }}
        onCreate={(fields, routines) =>
          void run(async () => {
            const bot = await buildBot({ ...fields, routines });
            setMade({ bot, routines: routines.length });
          })
        }
      />
    );
  }

  return (
    <main className="page" style={{ maxWidth: 760, margin: "0 auto" }}>
      <Link to="/bots" className="btn quiet" style={{ marginBottom: 22 }}>All bots</Link>
      <h1>What should your bot do?</h1>
      <p className="lead">Describe the job in your own words. I’ll set the bot up, and you check it before anything is created.</p>

      <form onSubmit={draft} className="card mt" style={{ display: "grid", gap: 14 }}>
        <label>
          <span className="lbl">The job</span>
          <textarea className="field" rows={4} required minLength={3} maxLength={2000} disabled={busy} placeholder="Say what it should do, and when if it should run by itself." value={description} onChange={(e) => describe(e.target.value)} style={{ paddingTop: 12, resize: "vertical" }} />
        </label>
        {!description && (
          <div className="stack" style={{ gap: 8 }}>
            <span className="muted small">Or start from one of these:</span>
            {IDEAS.map((idea) => (
              <button key={idea} type="button" className="btn quiet" style={{ height: "auto", padding: "10px 16px", textAlign: "left", justifyContent: "flex-start", whiteSpace: "normal" }} onClick={() => describe(idea)}>{idea}</button>
            ))}
          </div>
        )}
        {questions.map((q, i) => (
          <label key={q}>
            <span className="lbl">{q}</span>
            <input className="field" maxLength={500} disabled={busy} value={answers[i] ?? ""} onChange={(e) => setAnswers(answers.map((a, x) => (x === i ? e.target.value : a)))} />
          </label>
        ))}
        {questions.length > 0 && <p className="muted small">Leave one empty if you’re not sure, and I’ll do my best without it.</p>}
        {refusal && (
          <div role="status" className="stack">
            <p>{refusal.cannot}</p>
            {refusal.instead && (
              <>
                <p className="muted">What I could do: {refusal.instead}</p>
                <button type="button" className="btn ink" style={{ justifySelf: "start", alignSelf: "flex-start" }} onClick={() => describe(refusal.instead)}>Use that instead</button>
              </>
            )}
          </div>
        )}
        {why}
        {busy ? <Loading label="Setting up your bot" /> : (
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button className="btn go" type="submit" disabled={description.trim().length < 3}>{questions.length ? "Continue" : "Set it up"}</button>
            <button className="btn quiet" type="button" onClick={() => setSetup(BLANK)}>Set up by hand</button>
          </div>
        )}
      </form>
      <p className="muted small mt">Each setup counts as one message on your plan.</p>
    </main>
  );
}

type ReviewProps = {
  start: BotSetup;
  color: string;
  busy: boolean;
  problem: ReactNode;
  onBack: () => void;
  onCreate: (fields: Omit<Parameters<typeof buildBot>[0], "routines">, routines: Omit<RoutineSetup, "holidays">[]) => void;
};

function Review({ start, color, busy, problem, onBack, onCreate }: ReviewProps) {
  const [bot, setBot] = useState({ name: start.name, job: start.job, color, daily_limit_inr: start.daily_limit_inr, run_limit_inr: start.run_limit_inr });
  const [rules, setRules] = useState(start.rules);
  const [routines, setRoutines] = useState(() => start.routines.map((r, key) => ({ ...r, key })));
  const [nextKey, setNextKey] = useState(start.routines.length);
  const change = (key: number, patch: Partial<RoutineSetup>) => setRoutines((all) => all.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const ready = bot.name.trim() && routines.every((r) => r.name.trim() && r.instructions.trim() && r.schedule?.days.length !== 0);

  function submit(e: FormEvent) {
    e.preventDefault();
    onCreate(
      { ...bot, name: bot.name.trim(), job: bot.job.trim(), rules: Object.fromEntries(rules.map((r) => [r.id, r.choice])) },
      routines.map((r) => ({ name: r.name.trim(), instructions: r.instructions.trim(), schedule: r.schedule })),
    );
  }

  const list = (choice: string) => rules.filter((r) => r.choice === choice).map((r) => r.label.toLowerCase()).join(", ");

  return (
    <main className="page" style={{ maxWidth: 760, margin: "0 auto" }}>
      <button className="btn quiet" style={{ marginBottom: 22 }} onClick={onBack} disabled={busy}>Back</button>
      <h1>{start.name ? "Check your bot" : "New bot"}</h1>
      <p className="lead">{start.name ? "Change anything you like. Nothing is created until you say so." : "Give it one job. It keeps its own chats, memory and tasks."}</p>

      <form onSubmit={submit} className="mt" style={{ display: "grid", gap: 20 }}>
        {start.setup.length > 0 && (
          <section className="card alert">
            <h2>Before it can work</h2>
            <ul style={{ margin: "8px 0 0", paddingLeft: 20 }}>{start.setup.map((s) => <li key={s}>{s}{s.includes(" in Apps") && <> <Link to="/apps" target="_blank">Open Apps</Link></>}</li>)}</ul>
          </section>
        )}
        {start.limits.length > 0 && (
          <section className="card">
            <h2>Good to know</h2>
            <ul style={{ margin: "8px 0 0", paddingLeft: 20 }}>{start.limits.map((s) => <li key={s}>{s}</li>)}</ul>
          </section>
        )}

        <section className="card" style={{ display: "grid", gap: 14 }}>
          <h2>The bot</h2>
          <BotInputs value={bot} onChange={setBot} />
        </section>

        {routines.map((r) => (
          <section key={r.key} className="card" style={{ display: "grid", gap: 14 }}>
            <div className="between">
              <h2>What it does each time</h2>
              <button type="button" className="btn quiet" aria-label={`Remove ${r.name || "this routine"}`} onClick={() => setRoutines(routines.filter((x) => x.key !== r.key))}>Remove</button>
            </div>
            <label>
              <span className="lbl">Name</span>
              <input className="field" maxLength={80} required placeholder="Morning brief" value={r.name} onChange={(e) => change(r.key, { name: e.target.value })} />
            </label>
            <label>
              <span className="lbl">What to do</span>
              <textarea className="field" rows={5} maxLength={4000} required value={r.instructions} onChange={(e) => change(r.key, { instructions: e.target.value })} style={{ paddingTop: 12, resize: "vertical" }} />
            </label>
            <ScheduleFields value={r.schedule} onChange={(schedule) => change(r.key, { schedule })} holidays={r.holidays} />
          </section>
        ))}
        {routines.length < MAX_ROUTINES && (
          <button
            type="button"
            className="btn quiet"
            style={{ justifySelf: "start" }}
            onClick={() => {
              setRoutines([...routines, { key: nextKey, name: "", instructions: "", schedule: null, holidays: "" }]);
              setNextKey(nextKey + 1);
            }}
          >
            {routines.length ? "Add another routine" : "Add work it repeats"}
          </button>
        )}

        {rules.length > 0 && (
          <section className="card">
            <h2>What it may do</h2>
            {list("allow") && <p style={{ marginTop: 6 }}><strong>By itself:</strong> {list("allow")}.</p>}
            {list("ask") && <p style={{ marginTop: 6 }}><strong>After asking you:</strong> {list("ask")}.</p>}
            {list("never") && <p style={{ marginTop: 6 }}><strong>Never:</strong> {list("never")}.</p>}
            <details>
              <summary style={{ cursor: "pointer", lineHeight: "44px" }}>Change this</summary>
              <Rules rules={rules} busy={busy} onChange={(id, choice) => setRules(rules.map((x) => (x.id === id ? { ...x, choice } : x)))} />
            </details>
          </section>
        )}

        {problem}
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          <button className="btn go" type="submit" disabled={busy || !ready}>{busy ? "Creating…" : "Create bot"}</button>
          {routines.some((r) => r.schedule) && <span className="muted small">Its schedule stays off until you turn it on.</span>}
        </div>
      </form>
    </main>
  );
}
