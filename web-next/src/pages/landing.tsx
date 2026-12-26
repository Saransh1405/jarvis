import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RuleList } from "@/components/app/bot-form";
import { Logo } from "@/components/app/logo";
import { PlanPicker } from "@/components/app/plan-picker";
import { Finale } from "@/components/landing/finale";
import { Hero, type Turn } from "@/components/landing/hero";
import { Story } from "@/components/landing/story";
import { Reveal } from "@/components/motion/reveal";
import { SectionNav } from "@/components/motion/section-nav";
import { Spotlight } from "@/components/motion/spotlight";
import { Button } from "@/components/ui/button";
import { RULES } from "@/data/constants";
import { useTitle } from "@/lib/screen";
import { cn } from "@/lib/utils";

const SECTIONS = [{ id: "how", label: "How it works" }, { id: "rules", label: "Rules" }, { id: "plans", label: "Plans" }, { id: "questions", label: "Questions" }];
const QUESTIONS = [
  ["Can it spend my money?", "Not by itself. Bots can open a payment page and get it ready, but you do the paying. Buying, booking and sending on websites always asks first, and that can’t be turned off."],
  ["What does it remember about me?", "Useful things from your chats, like who your landlord is. You can read, change or remove every one of them, or download the lot."],
  ["What if it runs up a cost?", "Every bot has a daily limit in rupees and a limit for each task. When it reaches one, it stops and gives you what it has. You can see what each task cost."],
  ["Does it see my passwords?", "No. When a site needs you to sign in, you take over the browser and type it yourself. It goes to the website, not to the bot."],
];

function Header({ needsYou }: { needsYou: boolean }) {
  const [moved, setMoved] = useState(false);
  useEffect(() => {
    const look = () => setMoved(scrollY > 12);
    look();
    addEventListener("scroll", look, { passive: true });
    return () => removeEventListener("scroll", look);
  }, []);
  return (
    <header className="sticky top-0 z-40">
      <div aria-hidden="true" className={cn("absolute inset-0 border-b bg-background/85 backdrop-blur-md transition-opacity duration-300", !moved && "opacity-0")} />
      <div className="relative mx-auto flex h-18 max-w-6xl items-center justify-between px-4 sm:px-8">
        <Link to="/" aria-label="Jarvis" className="rounded-sm"><Logo needsYou={needsYou} /></Link>
        <nav aria-label="Main" className="flex items-center gap-1"><SectionNav sections={SECTIONS} className="max-lg:hidden lg:mr-3" /><Button asChild variant="ghost"><Link to="/signin">Sign in</Link></Button><Button asChild><Link to="/signup">Get started</Link></Button></nav>
      </div>
    </header>
  );
}

export default function Landing() {
  useTitle("Jarvis");
  const [turn, setTurn] = useState<Turn>("working"); // with the hero's sample request
  const [asking, setAsking] = useState(false); // the story has reached its question
  const [rules, setRules] = useState(() => RULES.filter((r) => ["send_email", "add_events", "web", "browser_submit"].includes(r.id)));
  useEffect(() => { // links to a section glide there, on this page only
    document.documentElement.classList.add("scroll-smooth");
    return () => document.documentElement.classList.remove("scroll-smooth");
  }, []);
  return (
    <div className="overflow-x-clip">
      <Header needsYou={turn === "asking" || asking} />
      <main>
        <Hero turn={turn} setTurn={setTurn} />
        <Story onAsking={setAsking} />

        <section id="rules" className="mx-auto grid max-w-6xl scroll-mt-10 gap-x-16 gap-y-10 px-4 py-20 sm:px-8 sm:py-28 lg:grid-cols-[1fr_1.4fr]">
          <Reveal><h2 className="text-3xl font-semibold tracking-[-0.028em]">You decide what needs asking</h2><p className="mt-4 max-w-[46ch] text-lg text-muted-foreground">Make a bot for any job by describing it. Each one follows the rules you set. Go on, change a few.</p></Reveal>
          <Reveal select="li"><RuleList name="landing" rules={rules} onChange={(id, choice) => setRules((all) => all.map((r) => (r.id === id ? { ...r, choice } : r)))} /></Reveal>
        </section>

        <section id="plans" className="mx-auto max-w-6xl scroll-mt-28 px-4 pb-20 sm:px-8 sm:pb-28">
          <Reveal><h2 className="mb-8 text-3xl font-semibold tracking-[-0.028em]">Plans</h2></Reveal>
          <Reveal select="li"><Spotlight className="rounded-xl"><PlanPicker action={(p) => <Button asChild variant={p.id === "pro" ? "default" : "outline"}><Link to="/signup">{p.price_inr ? `Choose ${p.name}` : "Start free"}</Link></Button>} /></Spotlight></Reveal>
          <p className="mt-4 text-muted-foreground">Daily limits restart every night. Paid plans renew monthly until you cancel.</p>
        </section>

        <section id="questions" className="mx-auto grid max-w-6xl scroll-mt-28 gap-x-16 gap-y-8 px-4 pb-24 sm:px-8 sm:pb-32 lg:grid-cols-[1fr_1.4fr]">
          <Reveal><h2 className="text-3xl font-semibold tracking-[-0.028em]">Fair questions</h2></Reveal>
          <Reveal select="details" className="divide-y border-y">{QUESTIONS.map(([q, a]) => <details key={q} className="group details-slide"><summary className="flex cursor-pointer list-none items-center justify-between gap-4 rounded-sm py-4.5 text-lg font-medium [&::-webkit-details-marker]:hidden">{q}<ChevronDown className="size-5 shrink-0 text-muted-foreground transition-transform duration-300 group-open:rotate-180" aria-hidden="true" /></summary><p className="max-w-[62ch] pb-5 text-base text-muted-foreground">{a}</p></details>)}</Reveal>
        </section>

        <Finale />
      </main>
      <footer className="border-t"><div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-8 sm:px-8"><Logo /><div className="flex gap-1"><Button asChild variant="ghost"><Link to="/signin">Sign in</Link></Button><Button asChild variant="outline"><Link to="/signup">Get started</Link></Button></div></div></footer>
    </div>
  );
}
