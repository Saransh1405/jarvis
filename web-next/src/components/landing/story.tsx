import { useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { AskCard, askWords } from "@/components/app/ask-card";
import { StepIcon } from "@/components/app/status";
import { Light } from "@/components/motion/light";
import { Reveal } from "@/components/motion/reveal";
import type { PendingAction, StepStatus } from "@/data/types";
import { cn } from "@/lib/utils";
import type { Story as Playing } from "./story-timeline";

/** Room to pin a scene, and a visitor who is fine with movement. Everyone else gets the same story as a normal page. */
const roomToPin = () => innerWidth >= 340 && innerHeight >= 620 && !matchMedia("(prefers-reduced-motion: reduce)").matches;
/** A phone's height changes as its address bar slides away, and the page mustn't swap layout mid-scroll. So there, only a new width counts. */
function usePinned() {
  const [pinned, setPinned] = useState(roomToPin);
  useEffect(() => {
    let width = innerWidth;
    const look = () => { if (innerWidth !== width || innerWidth >= 1024) setPinned(roomToPin()); width = innerWidth; };
    const calm = matchMedia("(prefers-reduced-motion: reduce)");
    const changed = () => setPinned(roomToPin());
    addEventListener("resize", look);
    calm.addEventListener("change", changed);
    return () => { removeEventListener("resize", look); calm.removeEventListener("change", changed); };
  }, []);
  return pinned;
}
type Answer = "yes" | "no" | null;

const CHAPTERS = [
  { title: "Say it in a sentence.", text: "Give Jarvis the errand the way you’d give it to a person. It works out the steps." },
  { title: "Close the tab. It keeps going.", text: "Longer jobs run as tasks. You can watch each step, see what it read, and check what it cost." },
  { title: "It stops when it’s your call.", text: "Before it sends, books or adds anything, you see exactly what will happen. It waits on Home until you answer." },
  { title: "Then it finishes the job.", text: "The result waits for you with its sources. Reminders and routine results can also reach you on Telegram." },
];
const STEPS = ["Compare train times", "Check your calendar for March", "Look at places to stay in Assagao", "Add the train to your calendar"];

/** The second Friday of next March. */
const train = (() => {
  const now = new Date();
  const d = new Date(now.getFullYear() + (now.getMonth() >= 2 ? 1 : 0), 2, 8, 20, 10);
  d.setDate(8 + ((5 - d.getDay() + 7) % 7));
  return d;
})();
const arrives = new Date(train.getTime() + 13.75 * 3_600_000);
const day = train.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }).replace(",", "");
const ASK: PendingAction = { action_id: "story", tool_name: "create_calendar_event", arguments: { title: "Evening sleeper to Goa", start: train.toISOString(), end: arrives.toISOString() } };

function Say() {
  return (
    <div className="space-y-4">
      <p className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-xs bg-bubble px-4 py-2.5 text-base text-bubble-foreground"><span className="sr-only">You: </span>Plan the Goa trip for March. We’d rather take the train.</p>
      <p data-story="reply" className="w-fit max-w-[85%] text-base"><span className="sr-only">Jarvis: </span>On it. I’ll compare trains, check your calendar and come back when there’s something to decide.</p>
    </div>
  );
}

/** done = steps finished, of 4. result = keep room for the result, for when it comes. */
function TaskCard({ done, answer, live = true, result = true }: { done: number; answer: Answer; live?: boolean; result?: boolean }) {
  const status = (i: number): StepStatus => (i < done ? (i === 3 && answer === "no" ? "skipped" : "done") : i > done || !live ? "pending" : i === 3 ? "waiting" : "running");
  return (
    <div className="rounded-2xl border bg-card p-6 text-left shadow-md sm:p-8">
      <p className="text-lg font-semibold">Plan the Goa trip for March</p>
      <ol className="mt-5 space-y-4">{STEPS.map((s, i) => <li key={s} className="flex items-center gap-3.5 text-base"><StepIcon status={status(i)} /><span className={cn("transition-colors duration-300", i > done && "text-muted-foreground")}>{s}</span></li>)}</ol>
      {result && <p className={cn("mt-6 border-t pt-5 text-base transition-opacity duration-500", done < 4 && "opacity-0")} aria-hidden={done < 4}>Take the evening sleeper on <strong className="font-semibold">{day}</strong>. It leaves at 8:10 pm and arrives by 10 am.{answer === "no" ? " Nothing was added to your calendar." : " It’s in your calendar."}</p>}
    </div>
  );
}

const Ask = ({ onAnswer }: { onAnswer: (a: Answer) => void }) => (
  <div className="rounded-2xl bg-attention-soft p-3 shadow-lg sm:p-4">
    <p className="px-2 pt-1 pb-3.5 text-lg font-semibold tracking-[-0.012em]">{askWords(ASK.tool_name).title}</p>
    <AskCard action={ASK} onYes={() => onAnswer("yes")} onNo={() => onAnswer("no")} />
  </div>
);

/** Works through its steps once when you reach it, up to the one that needs you. */
function Working() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { once: true, amount: 0.5 });
  const still = useReducedMotion();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (still) return setN(3);
    if (!seen || n >= 3) return;
    const t = setTimeout(() => setN(n + 1), 900);
    return () => clearTimeout(t);
  }, [seen, n, still]);
  return <div ref={ref}><TaskCard done={n} answer={null} live={seen} result={false} /></div>;
}

type Props = { answer: Answer; setAnswer: (a: Answer) => void; onAsking: (asking: boolean) => void };

function Stacked({ answer, setAnswer }: Props) {
  const end = useRef<HTMLLIElement>(null);
  const still = useReducedMotion();
  const choose = (a: Answer) => { setAnswer(a); end.current?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "center" }); };
  const scenes: ReactNode[] = [<div key="say" className="rounded-2xl border bg-card p-5 shadow-md sm:p-8"><Say /></div>, <Working key="work" />, <Ask key="ask" onAnswer={choose} />, <TaskCard key="done" done={4} answer={answer} />];
  return (
    <ol className="mx-auto max-w-6xl space-y-20 px-4 py-20 sm:px-8 sm:py-28 lg:space-y-28">
      {CHAPTERS.map((c, i) => (
        <li key={c.title} ref={i === 3 ? end : undefined} className="grid items-center gap-x-16 gap-y-7 lg:grid-cols-[1fr_1.08fr]">
          <Reveal><h3 className="text-3xl font-semibold tracking-[-0.028em]">{c.title}</h3><p className="mt-3 max-w-[46ch] text-lg text-muted-foreground">{c.text}</p></Reveal>
          <Reveal>{scenes[i]}</Reveal>
        </li>
      ))}
    </ol>
  );
}

/** One errand, start to finish, on a stage that stays put while you scroll. The scroll moves the scene; see story-timeline.ts. */
function Pinned({ answer, setAnswer, onAsking, onFail }: Props & { onFail: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  const playing = useRef<Playing>(null);
  const [beat, setBeat] = useState(0);
  const [done, setDone] = useState(0);
  useEffect(() => {
    let left = false;
    import("./story-timeline").then(({ play }) => { if (!left && root.current) playing.current = play(root.current, setBeat, setDone); }).catch(() => !left && onFail());
    return () => { left = true; playing.current?.stop(); playing.current = null; };
  }, [onFail]);
  useEffect(() => { onAsking(beat === 2); return () => onAsking(false); }, [beat, onAsking]);
  const choose = (a: Answer) => { setAnswer(a); playing.current?.go(3); };
  return (
    <div ref={root} className="relative h-[400vh]">
      <div className="sticky top-0 flex h-svh items-center overflow-clip pt-18">
        <div className="absolute inset-0 overflow-clip [mask-image:linear-gradient(transparent,black_30%,black_70%,transparent)]"><Light mood={beat === 2 ? "asking" : beat === 3 ? "done" : "working"} className="top-1/2 -right-[40%] h-[44rem] w-[180%] -translate-y-[40%] lg:right-[-10%] lg:h-[62rem] lg:w-[75%] lg:-translate-y-1/2" /></div>
        <div className="relative mx-auto grid w-full max-w-xl items-center gap-x-16 gap-y-5 px-4 sm:gap-y-8 sm:px-8 lg:max-w-6xl lg:grid-cols-[1fr_1.08fr]">
          <div className="flex flex-col gap-3 lg:flex-row lg:gap-7">
            <ol className="flex gap-1.5 lg:flex-col">
              {CHAPTERS.map((c, i) => (
                <li key={c.title}><button onClick={() => playing.current?.go(i)} aria-current={i === beat ? "step" : undefined} aria-label={`Part ${i + 1}: ${c.title}`} className="group grid h-6 w-12 place-items-center lg:h-13 lg:w-6 rounded-sm">
                  <span className={cn("h-0.75 w-full rounded-full lg:h-full lg:w-0.75 transition-[background-color,transform] duration-300", i === beat ? "bg-foreground" : "scale-75 bg-input/45 group-hover:bg-input")} />
                </button></li>
              ))}
            </ol>
            <div className="grid flex-1 lg:items-center">
              {CHAPTERS.map((c, i) => (
                <div key={c.title} className={cn("[grid-area:1/1] transition-[opacity,transform] ease-out", i === beat ? "delay-150 duration-500" : "opacity-0 duration-150", i < beat && "-translate-y-6", i > beat && "translate-y-6")}>
                  <h3 className="text-2xl font-semibold tracking-[-0.028em] sm:text-3xl lg:text-4xl">{c.title}</h3><p className="mt-2 max-w-[48ch] text-base text-muted-foreground sm:text-lg lg:mt-4 lg:max-w-[40ch]">{c.text}</p>
                </div>
              ))}
            </div>
          </div>
          <div className="relative grid items-center lg:min-h-116 *:[grid-area:1/1]">
            <div data-story="window" className="h-84 overflow-hidden rounded-2xl border bg-card shadow-lg">
              <div aria-hidden="true" className="flex h-11 items-end gap-2 border-b bg-secondary px-3"><span className="flex h-8 items-center rounded-t-md border border-b-0 bg-card px-4 text-xs font-medium">Jarvis</span></div>
              <div className="p-5 sm:p-8"><Say /></div>
            </div>
            <div data-story="task" className="invisible"><TaskCard done={done} answer={answer} /></div>
            <div data-story="ask" className="invisible"><Ask onAnswer={choose} /></div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function Story({ onAsking }: { onAsking: (asking: boolean) => void }) {
  const roomy = usePinned();
  const [failed, setFailed] = useState(false);
  const [fail] = useState(() => () => setFailed(true));
  const [answer, setAnswer] = useState<Answer>(null);
  const props = { answer, setAnswer, onAsking };
  return (
    <section id="how" aria-labelledby="how-title" className="bg-[linear-gradient(var(--background),var(--muted)_32rem,var(--muted)_calc(100%-24rem),var(--background))] dark:bg-none">
      <h2 id="how-title" className="sr-only">How it works</h2>
      {roomy && !failed ? <Pinned {...props} onFail={fail} /> : <Stacked {...props} />}
    </section>
  );
}
