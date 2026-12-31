import { ArrowUp, Check, LoaderCircle, Mic, Paperclip, Square, X } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Button } from "@/components/ui/button";
import type { FileRef } from "@/lib/api";
import { aboutFiles, useAttachments } from "@/lib/attachments";
import { canDictate, LONGEST, useDictation } from "@/lib/dictation";
import { cn } from "@/lib/utils";

type Props = { onSend: (text: string, files?: FileRef[]) => void; /** Whether files can come with it. */ attach?: boolean; examples: string[]; label: string; autoFocus?: boolean; busy?: boolean; onStop?: () => void; disabled?: boolean; className?: string; /** Names to put in with a tap, as @Name. */ mentions?: string[] };
const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

/**
 * The box for talking to Jarvis. It cycles through things you can ask, so nobody faces a blank field.
 * The cycling idea comes from Aceternity UI's "placeholders and vanish input", without the vanish effect.
 */
export function Composer({ onSend, examples, label, autoFocus, busy, onStop, disabled, className, attach = false, mentions = [] }: Props) {
  const [text, setText] = useState("");
  const [i, setI] = useState(0);
  const still = useReducedMotion();
  const files = useAttachments(attach);
  const picker = useRef<HTMLInputElement>(null);
  const voice = useDictation((words) => {
    setText((t) => (t.trim() ? `${t.trimEnd()} ${words}` : words));
    requestAnimationFrame(() => { const b = box.current; b?.focus(); b?.setSelectionRange(b.value.length, b.value.length); });
  });
  const speaking = voice.state !== "off";
  const empty = !text.trim() && !files.ready.length;
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (still || text || examples.length < 2) return;
    const t = setInterval(() => !document.hidden && setI((n) => (n + 1) % examples.length), 4500);
    return () => clearInterval(t);
  }, [still, text, examples.length]);
  const send = () => {
    if (empty || speaking || files.uploading || busy || disabled) return;
    onSend(text.trim() || aboutFiles(files.ready), files.ready);
    files.clear();
    setText("");
    box.current?.focus();
  };
  const mention = (name: string) => {
    const b = box.current;
    const [from, to] = b ? [b.selectionStart, b.selectionEnd] : [text.length, text.length];
    const before = text.slice(0, from);
    const put = `${before && !/\s$/.test(before) ? " " : ""}@${name} `;
    flushSync(() => setText(before + put + text.slice(to).trimStart())); // at once, so the cursor is after the name before the next key
    b?.focus();
    b?.setSelectionRange(from + put.length, from + put.length);
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); send(); }} className={cn("relative rounded-xl border border-input/70 bg-card shadow-md transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/25", files.over && "border-ring bg-selected", className)}>
      {files.items.length > 0 && (
        <ul aria-label="Attached files" className="flex flex-wrap gap-2 px-3 pt-3">
          {files.items.map((a) => (
            <li key={a.key} className={cn("flex max-w-full items-center gap-2 rounded-md bg-muted py-1 pr-1 pl-3 text-sm", a.error && "bg-destructive-soft")}>
              <span className="min-w-0"><span className="block max-w-56 truncate font-medium">{a.name}</span><span role="status" className="block text-xs text-muted-foreground empty:hidden">{a.error ?? (a.ref ? "" : a.doing)}</span></span>
              <Button type="button" size="icon-xs" variant="ghost" aria-label={`Remove ${a.name}`} onClick={() => files.remove(a)}><X /></Button>
            </li>
          ))}
        </ul>
      )}
      {mentions.length > 0 && (
        <div role="group" aria-label="Who should answer" className="flex flex-wrap items-center gap-1.5 px-3 pt-3">
          {mentions.map((n) => <button key={n} type="button" disabled={disabled} onClick={() => mention(n)} className="min-h-7 max-w-48 truncate rounded-md bg-secondary px-2.5 py-0.5 text-xs font-medium hover:brightness-[0.97] disabled:opacity-50 dark:hover:brightness-110">@{n}</button>)}
        </div>
      )}
      {(speaking || voice.problem) && (
        <div className="flex items-center gap-2.5 pt-2.5 pr-2 pl-4 text-sm">
          {voice.state === "listening" && <span aria-hidden="true" className="size-2 shrink-0 animate-pulse rounded-full bg-destructive motion-reduce:animate-none" />}
          <p role="status" className={cn("min-w-0", voice.problem && "text-destructive")}>
            {voice.problem || (voice.state === "asking" ? "Waiting for the microphone…" : voice.state === "writing" ? "Writing it down…" : "Listening. Tap the tick when you’re done.")}
          </p>
          {voice.state === "listening" && <span aria-hidden="true" className="text-muted-foreground tabular-nums">{clock(voice.seconds)}{voice.seconds >= LONGEST - 30 && ` of ${clock(LONGEST)}`}</span>}
          <span className="ml-auto flex shrink-0 gap-1">
            {voice.again && <Button type="button" size="sm" variant="ghost" onClick={voice.again}>Try again</Button>}
            {speaking ? <Button type="button" size="sm" variant="ghost" onClick={voice.cancel}>Cancel</Button> : <Button type="button" size="icon-sm" variant="ghost" aria-label="Dismiss" onClick={voice.cancel}><X /></Button>}
          </span>
        </div>
      )}
      <div className="flex items-end">
      {files.on && (
        <div className="py-2 pl-2">
          <input ref={picker} type="file" multiple hidden accept={files.accept} onChange={(e) => { files.add([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <Button type="button" size="icon" variant="ghost" disabled={disabled} aria-label="Attach files" title={`Attach images, ${files.recordings ? "recordings, videos, " : ""}PDFs or Office files. You can also paste or drop them.`} onClick={() => picker.current?.click()}><Paperclip /></Button>
        </div>
      )}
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
      <div className="flex gap-1 p-2">
        {files.recordings && canDictate() && (
          voice.state === "listening" ? <Button type="button" size="icon" variant="secondary" aria-label="Done speaking" title="Done speaking" onClick={voice.finish}><Check /></Button>
            : <Button type="button" size="icon" variant="ghost" disabled={disabled || speaking} aria-label="Speak your message" title="Speak your message. You can check the words before you send it." onClick={voice.start}>{speaking ? <LoaderCircle className="animate-spin motion-reduce:animate-none" /> : <Mic />}</Button>
        )}
        {busy ? <Button type="button" size="icon" aria-label="Stop answering" onClick={onStop}><Square className="fill-current" /></Button> : <Button type="submit" size="icon" aria-label="Send" disabled={empty || speaking || files.uploading || disabled}><ArrowUp /></Button>}
      </div>
      </div>
    </form>
  );
}
