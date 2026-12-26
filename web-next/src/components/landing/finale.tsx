import { useInView } from "motion/react";
import { useRef } from "react";
import { Link } from "react-router-dom";
import { Logo } from "@/components/app/logo";
import { Cta } from "@/components/motion/cta";
import { Light } from "@/components/motion/light";
import { Reveal } from "@/components/motion/reveal";

/** The logo's dot lights up only when Jarvis needs you. Here, it does. */
export function Finale() {
  const ref = useRef<HTMLElement>(null);
  const here = useInView(ref, { amount: 0.6 });
  return (
    <section ref={ref} className="relative isolate overflow-clip border-t py-28 sm:py-36">
      <Light mood={here ? "asking" : "working"} className="top-1/2 left-1/2 -z-1 h-[40rem] w-[72rem] max-w-[180%] -translate-1/2" />
      <Reveal select="[data-in]" className="mx-auto flex max-w-xl flex-col items-center px-4 text-center">
        <span data-in><Logo needsYou={here} wordmark={false} className="[&_svg]:size-20" /></span>
        <h2 data-in className="mt-8 text-4xl font-semibold tracking-[-0.035em] sm:text-5xl">Your turn.</h2>
        <p data-in className="mt-4 text-lg text-muted-foreground">Give Jarvis one errand you’ve been putting off.</p>
        <div data-in className="mt-8"><Cta asChild><Link to="/signup">Create your account</Link></Cta></div>
      </Reveal>
    </section>
  );
}
