import { CalendarDays, Mail, Plane, ReceiptText, ShoppingBasket, type LucideIcon } from "lucide-react";
import { motion, useTransform, type MotionValue } from "motion/react";
import { EASE, TIME } from "@/components/motion/system";
import { cn } from "@/lib/utils";

/** near = how far it moves with the pointer and the scroll. Nearer things move more. */
const TILES: { icon: LucideIcon; at: string; near: number; tilt: number }[] = [
  { icon: Mail, at: "right-[5%] top-[7rem] max-sm:hidden lg:right-auto lg:left-[1.5%] lg:top-[4rem]", near: 0.9, tilt: -9 },
  { icon: Plane, at: "right-[21%] top-[14rem] max-sm:hidden lg:right-auto lg:left-[36%] lg:top-[34rem]", near: 0.5, tilt: 8 },
  { icon: CalendarDays, at: "right-[7%] top-[21rem] max-sm:hidden lg:right-auto lg:left-[10%] lg:top-[41rem]", near: 1.1, tilt: 6 },
  { icon: ReceiptText, at: "left-[23%] top-[36rem] max-lg:hidden", near: 0.7, tilt: -6 },
  { icon: ShoppingBasket, at: "left-[44%] top-[5rem] max-lg:hidden", near: 0.6, tilt: 10 },
];

function Tile({ icon: Icon, at, near, tilt, i, x, y, left }: (typeof TILES)[number] & { i: number; x: MotionValue<number>; y: MotionValue<number>; left: MotionValue<number> }) {
  const tx = useTransform(x, (v) => v * 22 * near);
  const ty = useTransform([y, left], ([v = 0, l = 0]: number[]) => v * 16 * near - l * 140 * near);
  return (
    <motion.div style={{ x: tx, y: ty }} className={cn("absolute", at)}>
      <motion.div initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 0.4 + near * 0.35, scale: 1 }} transition={{ duration: TIME.enter, ease: EASE, delay: 0.5 + i * 0.09 }}>
        <div className="animate-float" style={{ animationDelay: `${i * -2.3}s` }}>
          <span className="grid size-13 place-items-center rounded-xl border bg-card text-muted-foreground shadow-md" style={{ rotate: `${tilt}deg` }}><Icon className="size-5.5" strokeWidth={1.75} /></span>
        </div>
      </motion.div>
    </motion.div>
  );
}

/** Small errands drifting behind the words. Left out on phones, where there's no room beside the text. */
export function Errands(props: { x: MotionValue<number>; y: MotionValue<number>; left: MotionValue<number> }) {
  return <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-1 mx-auto max-w-7xl">{TILES.map((t, i) => <Tile key={i} {...t} {...props} i={i} />)}</div>;
}
