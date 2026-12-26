import { Check, ChevronDown } from "lucide-react";
import { AnimatePresence, motion, useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AskCard, askWords } from "@/components/app/ask-card";
import { RuleList } from "@/components/app/bot-form";
import { Logo } from "@/components/app/logo";
import { PlanPicker } from "@/components/app/plan-picker";
import { StepIcon } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { RULES } from "@/data/constants";
import type { PendingAction, StepStatus } from "@/data/types";
import { useTitle } from "@/lib/screen";
import { cn } from "@/lib/utils";

const tomorrow = (h: number, m = 0) => { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(h, m, 0, 0); return d.toISOString(); };
const DEMOS: { tab: string; asked: string; action: PendingAction; yes: string; no: string }[] = [
  { tab: "Write an email", asked: "Tell Arjun the rent is coming, and ask about the tap.", yes: "Sent. If Arjun replies, Jarvis tells you.", no: "Not sent. The draft is gone, and nobody saw it.", action: { action_id: "d1", tool_name: "send_email", arguments: { to: ["arjun@example.com"], subject: "Re: Rent for January", body: "Hi Arjun,\n\nRent will go out on the 1st as usual. Could someone look at the kitchen tap this week? It’s still dripping.\n\nThanks,\nAsha" } } },
  { tab: "Book a time", asked: "Find 30 minutes with Nisha this week.", yes: "It’s in your calendar, and Nisha has the invitation.", no: "Nothing was added, and Nisha wasn’t invited.", action: { action_id: "d2", tool_name: "create_calendar_event", arguments: { title: "Follow-up with Nisha", start: tomorrow(16), end: tomorrow(16, 30), attendees: ["nisha@example.com"] } } },
  { tab: "Pay a bill", asked: "Pay this month’s electricity bill.", yes: "In the app, the payment page opens here and you pay it yourself.", no: "The task stops. Nothing was paid.", action: { action_id: "d3", tool_name: "browser_hand_over", arguments: { website: "power.example.in", bot_says: "The bill is ₹1,840, due Monday. Jarvis never enters card details, so this part is yours." } } },
];

/** The product's real approval card, working, with sample requests. */
function Demo() {
  const [i, setI] = useState(0);
  const [answer, setAnswer] = useState<"yes" | "no" | null>(null);
  const d = DEMOS[i]!;
  return (
    <div>
      <div role="group" aria-label="Choose an example" className="mb-4 flex flex-wrap gap-1">
        {DEMOS.map((x, n) => <button key={x.tab} aria-pressed={n === i} onClick={() => { setI(n); setAnswer(null); }} className={cn("h-10 rounded-md px-3.5 font-medium text-muted-foreground hover:bg-accent hover:text-foreground", n === i && "bg-secondary text-foreground")}>{x.tab}</button>)}
      </div>
      <p className="mb-3 ml-auto w-fit max-w-[85%] rounded-xl rounded-br-xs bg-bubble text-bubble-foreground px-4 py-2.5 text-base"><span className="sr-only">You: </span>{d.asked}</p>
      <div className="min-h-104 sm:min-h-108">
        <AnimatePresence mode="wait" initial={false}>
          {answer ? (
            <motion.div key={`${i}-done`} role="status" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }} className="flex flex-wrap items-center gap-4 rounded-2xl bg-muted p-6">
              <span className={cn("grid size-10 place-items-center rounded-full", answer === "yes" ? "bg-success-soft text-success" : "bg-secondary text-muted-foreground")}><Check aria-hidden="true" className="size-5" /></span><p className="min-w-0 flex-1 basis-48 text-base">{answer === "yes" ? d.yes : d.no}</p><Button variant="outline" size="sm" onClick={() => setAnswer(null)}>Undo</Button>
            </motion.div>
          ) : (
            <motion.div key={i} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10, scale: 0.985 }} transition={{ duration: 0.2 }} className="rounded-2xl bg-attention-soft p-3 sm:p-4">
              <h2 className="px-2 pt-1 pb-3.5 text-lg font-semibold tracking-[-0.012em]">{askWords(d.action.tool_name).title}</h2>
              <AskCard action={d.action} onYes={() => setAnswer("yes")} onNo={() => setAnswer("no")} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}

const STEPS = ["Compare train times", "Check your calendar for March", "Look at places to stay in Assagao", "Draft the itinerary"];
/** Plays once when you reach it. With reduced motion it's simply finished. */
function Progress() {
  const ref = useRef<HTMLOListElement>(null);
  const seen = useInView(ref, { once: true, amount: 0.6 });
  const still = useReducedMotion();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (still) return setN(STEPS.length);
    if (!seen || n >= STEPS.length) return;
    const t = setTimeout(() => setN(n + 1), 1100);
    return () => clearTimeout(t);
  }, [seen, n, still]);
  const status = (i: number): StepStatus => (i < n ? "done" : i === n && seen ? "running" : "pending");
  return (
    <div className="rounded-2xl border bg-card p-6 shadow-md sm:p-8">
      <p className="text-lg font-semibold">Plan the Goa trip for March</p>
      <ol ref={ref} className="mt-5 space-y-4">{STEPS.map((s, i) => <li key={s} className="flex items-center gap-3.5 text-base"><StepIcon status={status(i)} /><span className={cn("transition-colors", i > n && "text-muted-foreground")}>{s}</span></li>)}</ol>
      <p className={cn("mt-6 border-t pt-5 text-base transition-opacity duration-500", n < STEPS.length && "opacity-0")} aria-hidden={n < STEPS.length}>Take the evening sleeper on <strong className="font-semibold">Friday 13 March</strong>. It leaves at 8:10 pm and arrives by 10 am.</p>
    </div>
  );
}

const QUESTIONS = [
  ["Can it spend my money?", "Not by itself. Bots can open a payment page and get it ready, but you do the paying. Buying, booking and sending on websites always asks first, and that can’t be turned off."],
  ["What does it remember about me?", "Useful things from your chats, like who your landlord is. You can read, change or remove every one of them, or download the lot."],
  ["What if it runs up a cost?", "Every bot has a daily limit in rupees and a limit for each task. When it reaches one, it stops and gives you what it has. You can see what each task cost."],
  ["Does it see my passwords?", "No. When a site needs you to sign in, you take over the browser and type it yourself. It goes to the website, not to the bot."],
];

export default function Landing() {
  useTitle("Jarvis");
  const [rules, setRules] = useState(() => RULES.filter((r) => ["send_email", "add_events", "web", "browser_submit"].includes(r.id)));
  return (
    <div className="overflow-x-clip">
      <header className="mx-auto flex h-18 max-w-6xl items-center justify-between px-4 sm:px-8">
        <Link to="/" aria-label="Jarvis" className="rounded-sm"><Logo needsYou /></Link>
        <nav aria-label="Main" className="flex items-center gap-1"><Button asChild variant="ghost" className="max-sm:hidden"><a href="#plans">Plans</a></Button><Button asChild variant="ghost"><Link to="/signin">Sign in</Link></Button><Button asChild><Link to="/signup">Get started</Link></Button></nav>
      </header>
      <main>
        <section className="mx-auto grid max-w-6xl gap-x-16 gap-y-12 px-4 pt-10 pb-20 sm:px-8 lg:grid-cols-[1fr_1.08fr] lg:pt-20">
          <div className="lg:pt-10">
            <h1 className="text-[clamp(2rem,10.2vw,2.75rem)] leading-[1.08] font-semibold tracking-[-0.035em] sm:text-[3.5rem] sm:leading-[1.06]">Hand it over.<br />Keep the final say.</h1>
            <p className="mt-5 max-w-[44ch] text-lg text-muted-foreground">Jarvis does your errands in the background. Before it sends, books or buys anything, it shows you exactly what will happen and waits.</p>
            <div className="mt-8 flex flex-wrap gap-3"><Button asChild size="lg"><Link to="/signup">Create your account</Link></Button><Button asChild size="lg" variant="outline"><a href="#plans">See plans</a></Button></div>
            <p className="mt-4 text-muted-foreground">Free for 20 messages and 2 tasks a day.</p>
          </div>
          <Demo />
        </section>

        <section className="bg-muted py-20 sm:py-28">
          <div className="mx-auto grid max-w-6xl items-center gap-x-16 gap-y-10 px-4 sm:px-8 lg:grid-cols-[1.08fr_1fr]">
            <Progress />
            <div className="max-lg:row-start-1"><h2 className="text-3xl font-semibold tracking-[-0.028em]">Close the tab. It keeps going.</h2><p className="mt-4 max-w-[50ch] text-lg text-muted-foreground">Longer jobs run as tasks. You can watch each step, see what it read, and check what it cost. When it needs you, it waits on Home. Reminders and routine results can also reach you on Telegram.</p></div>
          </div>
        </section>

        <section className="mx-auto grid max-w-6xl gap-x-16 gap-y-10 px-4 py-20 sm:px-8 sm:py-28 lg:grid-cols-[1fr_1.4fr]">
          <div><h2 className="text-3xl font-semibold tracking-[-0.028em]">You decide what needs asking</h2><p className="mt-4 max-w-[46ch] text-lg text-muted-foreground">Make a bot for any job by describing it. Each one follows the rules you set. Go on, change a few.</p></div>
          <RuleList name="landing" rules={rules} onChange={(id, choice) => setRules((all) => all.map((r) => (r.id === id ? { ...r, choice } : r)))} />
        </section>

        <section id="plans" className="mx-auto max-w-6xl scroll-mt-8 px-4 pb-20 sm:px-8 sm:pb-28">
          <h2 className="mb-8 text-3xl font-semibold tracking-[-0.028em]">Plans</h2>
          <PlanPicker action={(p) => <Button asChild variant={p.id === "pro" ? "default" : "outline"}><Link to="/signup">{p.price_inr ? `Choose ${p.name}` : "Start free"}</Link></Button>} />
          <p className="mt-4 text-muted-foreground">Daily limits restart every night. Paid plans renew monthly until you cancel.</p>
        </section>

        <section className="mx-auto grid max-w-6xl gap-x-16 gap-y-8 px-4 pb-24 sm:px-8 lg:grid-cols-[1fr_1.4fr]">
          <h2 className="text-3xl font-semibold tracking-[-0.028em]">Fair questions</h2>
          <div className="divide-y border-y">{QUESTIONS.map(([q, a]) => <details key={q} className="group"><summary className="flex cursor-pointer list-none items-center justify-between gap-4 rounded-sm py-4.5 text-lg font-medium [&::-webkit-details-marker]:hidden">{q}<ChevronDown className="size-5 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" /></summary><p className="max-w-[62ch] pb-5 text-base text-muted-foreground">{a}</p></details>)}</div>
        </section>
      </main>
      <footer className="border-t"><div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-8 sm:px-8"><Logo /><div className="flex gap-1"><Button asChild variant="ghost"><Link to="/signin">Sign in</Link></Button><Button asChild variant="outline"><Link to="/signup">Get started</Link></Button></div></div></footer>
    </div>
  );
}
