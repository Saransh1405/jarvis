import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

/*
  The pinned story's movement, tied to the scroll. Loaded only where the story is pinned.
  The stage is held by position: sticky, so scrolling itself is never touched.
  The timeline is 10 long; the four parts start at 0, 2.4, 5 and 7.6.
*/
gsap.registerPlugin(ScrollTrigger);

const STARTS = [0, 2.4, 5, 7.6];
const TICKS = [3.1, 3.8, 4.5, 7.9]; // when each step of the task is finished
const RESTS = [0, 3, 6.3, 9]; // a settled moment in each part, for jumping to it
/** The words are beside the stage, not above it, so a card can rise without covering them. */
const beside = () => innerWidth >= 1024;
export type Story = { go: (part: number) => void; stop: () => void };

export function play(root: HTMLElement, onBeat: (n: number) => void, onDone: (n: number) => void): Story {
  const part = (name: string) => root.querySelector(`[data-story="${name}"]`);
  const [page, task, ask, reply] = [part("window"), part("task"), part("ask"), part("reply")];
  let trigger: ScrollTrigger | undefined;
  const scene = gsap.context(() => {
    const tl = gsap.timeline({
      defaults: { ease: "power2.inOut" },
      scrollTrigger: { trigger: root, start: "top top", end: "bottom bottom", scrub: 0.4, invalidateOnRefresh: true },
      onUpdate: () => {
        const t = tl.time();
        onBeat(STARTS.filter((s) => t >= s).length - 1);
        onDone(TICKS.filter((s) => t >= s).length);
      },
    });
    trigger = tl.scrollTrigger;
    tl.fromTo(reply, { opacity: 0, y: 14 }, { opacity: 1, y: 0, duration: 0.7 }, 0.2)
      // The tab closes, and the task stays.
      .to(page, { autoAlpha: 0, y: -40, scale: 0.92, duration: 0.8 }, 2)
      .fromTo(task, { autoAlpha: 0, y: 90 }, { autoAlpha: 1, y: 0, duration: 0.9 }, 2.1)
      // It steps back, and the question comes forward.
      .to(task, { y: () => (beside() ? -64 : -12), scale: 0.92, opacity: 0.35, duration: 0.8 }, 4.7)
      .fromTo(ask, { autoAlpha: 0, y: 110 }, { autoAlpha: 1, y: () => (beside() ? 24 : 16), duration: 0.8 }, 4.8)
      // Answered: it goes, and the work comes back.
      .to(ask, { autoAlpha: 0, y: -70, scale: 0.96, duration: 0.7 }, 7.2)
      .to(task, { y: 0, scale: 1, opacity: 1, duration: 0.7 }, 7.4)
      .set({}, {}, 10);
  }, root);
  return {
    go: (n) => {
      if (trigger) window.scrollTo({ top: trigger.start + (trigger.end - trigger.start) * (RESTS[n]! / 10), behavior: "smooth" });
    },
    stop: () => scene.revert(),
  };
}
