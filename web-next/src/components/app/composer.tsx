import { ArrowUp, Square } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Props = { onSend: (text: string) => void; examples: string[]; label: string; autoFocus?: boolean; busy?: boolean; onStop?: () => void; disabled?: boolean; className?: string };
/**
 * The box for talking to Jarvis. It cycles through things you can ask, so nobody faces a blank field.
 * The cycling idea comes from Aceternity UI's "placeholders and vanish input", without the vanish effect.
 */
export function Composer({ onSend, examples, label, autoFocus, busy, onStop, disabled, className }: Props) {
  const [text, setText] = useState("");
  const [i, setI] = useState(0);
  const still = useReducedMotion();
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (still || text || examples.length < 2) return;
    const t = setInterval(() => !document.hidden && setI((n) => (n + 1) % examples.length), 4500);
    return () => clearInterval(t);
  }, [still, text, examples.length]);
  const send = () => {
    if (!text.trim() || busy || disabled) return;
    onSend(text.trim());
    setText("");
    box.current?.focus();
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); send(); }} className={cn("relative flex items-end rounded-xl border border-input/70 bg-card shadow-md transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/25", className)}>
      <div className="relative min-w-0 flex-1">
        {!text && (
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 flex items-center overflow-hidden px-4 text-base text-muted-foreground">
            <AnimatePresence mode="wait" initial={false}>
              <motion.span key={i} className="truncate" initial={{ y: 8, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -8, opacity: 0 }} transition={{ duration: 0.22 }}>{examples[i % examples.length]}</motion.span>
            </AnimatePresence>
          </div>
        )}
        <textarea
          ref={box} aria-label={label} rows={1} autoFocus={autoFocus} disabled={disabled} value={text} maxLength={4000}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
          className="block field-sizing-content max-h-48 min-h-14 w-full resize-none bg-transparent px-4 py-4 text-base outline-none"
        />
      </div>
      <div className="p-2">
        {busy ? <Button type="button" size="icon" aria-label="Stop answering" onClick={onStop}><Square className="fill-current" /></Button> : <Button type="submit" size="icon" aria-label="Send" disabled={!text.trim() || disabled}><ArrowUp /></Button>}
      </div>
    </form>
  );
}
