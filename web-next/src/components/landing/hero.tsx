import { Check, Loader } from "lucide-react";
import { AnimatePresence, motion, useMotionValue, useReducedMotion, useScroll, useSpring, useTransform } from "motion/react";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import { Link } from "react-router-dom";
import { AskCard, askWords } from "@/components/app/ask-card";
import { Cta } from "@/components/motion/cta";
import { Headline } from "@/components/motion/headline";
import { Light, type Mood } from "@/components/motion/light";
import { EASE, FOLLOW, TIME, useMedia } from "@/components/motion/system";
import { Button } from "@/components/ui/button";
import type { PendingAction } from "@/data/types";
import { cn } from "@/lib/utils";
import { Errands } from "./errands";

const tomorrow = (h: number, m = 0) => { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(h, m, 0, 0); return d.toISOString(); };
const DEMOS: { tab: string; asked: string; doing: string; action: PendingAction; yes: string; no: string }[] = [
  { tab: "Write an email", asked: "Tell Arjun the rent is coming, and ask about the tap.", doing: "Writing the email", yes: "Sent. If Arjun replies, Jarvis tells you.", no: "Not sent. The draft is gone, and nobody saw it.", action: { action_id: "d1", tool_name: "send_email", arguments: { to: ["arjun@example.com"], subject: "Re: Rent for January", body: "Hi Arjun,\n\nRent will go out on the 1st as usual. Could someone look at the kitchen tap this week? It’s still dripping.\n\nThanks,\nAsha" } } },
  { tab: "Book a time", asked: "Find 30 minutes with Nisha this week.", doing: "Finding a free time", yes: "It’s in your calendar, and Nisha has the invitation.", no: "Nothing was added, and Nisha wasn’t invited.", action: { action_id: "d2", tool_name: "create_calendar_event", arguments: { title: "Follow-up with Nisha", start: tomorrow(16), end: tomorrow(16, 30), attendees: ["nisha@example.com"] } } },
  { tab: "Pay a bill", asked: "Pay this month’s electricity bill.", doing: "Opening the electricity website", yes: "In the app, the payment page opens here and you pay it yourself.", no: "The task stops. Nothing was paid.", action: { action_id: "d3", tool_name: "browser_hand_over", arguments: { website: "power.example.in", bot_says: "The bill is ₹1,840, due Monday. Jarvis never enters card details, so this part is yours." } } },
];
/** Whose turn it is with the sample request, or how it was answered. */
export type Turn = "working" | "asking" | "yes" | "no";
const MOOD: Record<Turn, Mood> = { working: "working", asking: "asking", yes: "done", no: "working" };

const enter = (delay: number, y = 16) => ({ initial: { opacity: 0, y }, animate: { opacity: 1, y: 0 }, transition: { duration: TIME.enter, ease: EASE, delay } });

type Props = { turn: Turn; setTurn: (t: Turn) => void };

/** The product's real approval card, with sample requests. Each is asked, worked on, then brought to you. A yes sends it off upwards, a no sets it down. */
function Demo({ turn, setTurn }: Props) {
  const [i, setI] = useState(0);
  const still = useReducedMotion();
  const first = useRef(true);
  const answer = turn === "yes" || turn === "no" ? turn : null;
  useEffect(() => {
    if (turn !== "working") return;
    const t = setTimeout(() => { first.current = false; setTurn("asking"); }, still ? 0 : first.current ? 1700 : 800);
    return () => clearTimeout(t);
  }, [turn, i, still, setTurn]);
  const d = DEMOS[i]!;
  const leave = { yes: { opacity: 0, y: -56, scale: 0.96 }, no: { opacity: 0, y: 24, scale: 0.98 }, next: { opacity: 0, x: -24 } };
  return (
    <div>
      <motion.div {...enter(0.25)} role="group" aria-label="Choose an example" className="mb-4 flex flex-wrap gap-1">
        {DEMOS.map((x, n) => (
          <button key={x.tab} aria-pressed={n === i} onClick={() => { setI(n); setTurn("working"); }} className={cn("relative isolate h-10 rounded-md px-3.5 font-medium text-muted-foreground transition-colors hover:text-foreground", n === i && "text-foreground")}>
            {n === i && <motion.span layoutId="demo-tab" transition={{ duration: TIME.state, ease: EASE }} className="absolute inset-0 -z-1 rounded-md bg-secondary" />}{x.tab}
          </button>
        ))}
      </motion.div>
      <motion.div {...enter(0.45)} className="mb-3 flex justify-end">
        <motion.p key={i} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: TIME.state, ease: EASE }} className="w-fit max-w-[85%] rounded-xl rounded-br-xs bg-bubble px-4 py-2.5 text-base text-bubble-foreground"><span className="sr-only">You: </span>{d.asked.split(" ").map((w, n) => <motion.span key={n} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.2, delay: (first.current ? 0.5 : 0) + n * 0.035 }}>{w} </motion.span>)}</motion.p>
      </motion.div>
      <motion.div {...enter(0.65, 28)} className="min-h-112 sm:min-h-116">
        <AnimatePresence mode="wait" initial={false} custom={answer ?? "next"}>
          {answer ? (
            <motion.div key={`${i}-done`} role="status" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: TIME.state, ease: EASE }} className="flex flex-wrap items-center gap-4 rounded-2xl border bg-card p-6 shadow-md">
              <motion.span initial={{ scale: 0.6 }} animate={{ scale: 1 }} transition={{ duration: TIME.state, ease: EASE, delay: 0.1 }} className={cn("grid size-10 place-items-center rounded-full", answer === "yes" ? "bg-success-soft text-success" : "bg-secondary text-muted-foreground")}><Check aria-hidden="true" className="size-5" /></motion.span>
              <p className="min-w-0 flex-1 basis-48 text-base">{answer === "yes" ? d.yes : d.no}</p><Button variant="outline" size="sm" onClick={() => setTurn("asking")}>Undo</Button>
            </motion.div>
          ) : turn === "working" ? (
            <motion.div key={`${i}-working`} role="status" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.2, ease: EASE }} className="flex items-center gap-3.5 rounded-2xl border bg-card p-6 text-base shadow-md">
              <Loader className="size-5 animate-spin text-link [animation-duration:1.6s]" aria-hidden="true" />{d.doing}
            </motion.div>
          ) : (
            <motion.div key={i} variants={{ out: (how: keyof typeof leave) => leave[how] }} initial={{ opacity: 0, y: 36, scale: 0.97 }} animate={{ opacity: 1, y: 0, x: 0, scale: 1, transition: { duration: 0.6, ease: EASE } }} exit="out" transition={{ duration: 0.26, ease: EASE }} className="relative isolate">
              {/* The next requests, waiting their turn. */}
              {[2, 1].map((n) => <div key={n} aria-hidden="true" className="absolute inset-0 -z-1 rounded-2xl border border-attention-line/60 bg-attention-soft" style={{ transform: `translateY(${n * 11}px) scaleX(${1 - n * 0.045})`, opacity: 1 - n * 0.3 }} />)}
              <div className="rounded-2xl bg-attention-soft p-3 shadow-lg sm:p-4">
                <h2 className="px-2 pt-1 pb-3.5 text-lg font-semibold tracking-[-0.012em]">{askWords(d.action.tool_name).title}</h2>
                <AskCard action={d.action} onYes={() => setTurn("yes")} onNo={() => setTurn("no")} />
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>
    </div>
  );
}

export function Hero({ turn, setTurn }: Props) {
  const ref = useRef<HTMLElement>(null);
  const still = useReducedMotion();
  const wide = useMedia("(min-width: 1024px)");
  const [px, py] = [useMotionValue(0), useMotionValue(0)]; // the pointer, -1 to 1 from the middle
  const [sx, sy] = [useSpring(px, FOLLOW), useSpring(py, FOLLOW)];
  const lightX = useTransform(sx, (v) => v * 36);
  const lightY = useTransform(sy, (v) => v * 28);
  const cardX = useTransform(sx, (v) => v * -5);
  const cardY = useTransform(sy, (v) => v * -4);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end start"] });
  const copyY = useTransform(scrollYProgress, [0, 1], [0, 90]); // falls behind the card as you leave
  const move = (e: PointerEvent<HTMLElement>) => {
    if (e.pointerType !== "mouse" || still) return;
    const r = e.currentTarget.getBoundingClientRect();
    px.set(((e.clientX - r.left) / r.width) * 2 - 1);
    py.set(((e.clientY - r.top) / r.height) * 2 - 1);
  };
  return (
    <section ref={ref} onPointerMove={move} className="relative isolate">
      <div className="absolute inset-x-0 -top-18 bottom-0 -z-1 overflow-clip [mask-image:linear-gradient(black_60%,transparent)]"><motion.div style={{ x: lightX, y: lightY }} className="absolute inset-0 top-18"><Light mood={MOOD[turn]} className="-top-24 -right-[25%] h-[46rem] w-[130%] lg:-top-40 lg:right-[-12%] lg:h-[60rem] lg:w-[80%]" /></motion.div></div>
      <Errands x={sx} y={sy} left={scrollYProgress} />
      <div className="mx-auto grid max-w-6xl gap-x-16 gap-y-12 px-4 pt-10 pb-20 sm:px-8 lg:grid-cols-[1fr_1.08fr] lg:pt-20">
        <motion.div className="lg:pt-10" style={{ y: wide && !still ? copyY : 0 }}>
          <Headline lines={["Hand it over.", "Keep the final say."]} className="text-[clamp(2rem,10.2vw,2.75rem)] leading-[1.08] font-semibold tracking-[-0.035em] sm:text-[3.5rem] sm:leading-[1.06]" />
          <motion.p {...enter(0.5)} className="mt-5 max-w-[44ch] text-lg text-muted-foreground">Jarvis does your errands in the background. Before it sends, books or buys anything, it shows you exactly what will happen and waits.</motion.p>
          <motion.div {...enter(0.6)} className="mt-8 flex flex-wrap gap-3"><Cta asChild><Link to="/signup">Create your account</Link></Cta><Cta asChild variant="outline"><a href="#plans">See plans</a></Cta></motion.div>
          <motion.p {...enter(0.7)} className="mt-4 text-muted-foreground">Free for 20 messages and 2 tasks a day.</motion.p>
        </motion.div>
        <motion.div style={{ x: cardX, y: cardY }} className="min-w-0"><Demo turn={turn} setTurn={setTurn} /></motion.div>
      </div>
    </section>
  );
}
