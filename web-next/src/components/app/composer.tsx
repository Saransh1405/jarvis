import { ArrowUp, Check, LoaderCircle, Mic, Paperclip, Square, X } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { BotAvatar } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import type { Bot } from "@/data/types";
import type { FileRef } from "@/lib/api";
import { aboutFiles, useAttachments } from "@/lib/attachments";
import { canDictate, LONGEST, useDictation } from "@/lib/dictation";
import { cn } from "@/lib/utils";

type Props = { onSend: (text: string, files?: FileRef[]) => void; /** Whether files can come with it. */ attach?: boolean; examples: string[]; label: string; autoFocus?: boolean; busy?: boolean; onStop?: () => void; disabled?: boolean; className?: string; /** Bots to name as @Name, with a tap or by typing @. */ mentions?: Pick<Bot, "name" | "color" | "paused">[] };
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
    requestAnimationFrame(() => { const b = box.current; b?.focus(); b?.setSelectionRange(b.value.length, b.value.length); setCaret(b?.value.length ?? 0); });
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
  // Typing @ lists the bots, narrowed by what follows it. Names can have spaces, so the search runs to the cursor.
  const [caret, setCaret] = useState(0);
  const [focused, setFocused] = useState(false);
  const [active, setActive] = useState(0);
  const [closedAt, setClosedAt] = useState(-1); // the @ whose list was closed with Escape
  const list = useId();
  const typed = mentions.length ? /(^|\s)@([^@\n]*)$/.exec(text.slice(0, caret)) : null;
  const at = typed ? typed.index + typed[1].length : -1;
  const query = typed?.[2].toLowerCase() ?? "";
  const done = query.endsWith(" ") && mentions.some((b) => b.name.toLowerCase() === query.trimEnd()); // "@Sales " is finished, even beside "Sales bot"
  const options = typed && !done && focused && !disabled && at !== closedAt
    ? mentions.filter((b) => ` ${b.name.toLowerCase()}`.includes(` ${query}`)) : [];
  const chosen = Math.min(active, options.length - 1);
  const mention = (name: string, start?: number) => {
    const b = box.current;
    let [from, to] = b ? [b.selectionStart, b.selectionEnd] : [text.length, text.length];
    if (start !== undefined) from = start; // takes the place of what was typed
    const before = text.slice(0, from);
    const put = `${before && !/\s$/.test(before) ? " " : ""}@${name} `;
    flushSync(() => { setText(before + put + text.slice(to).trimStart()); setCaret(from + put.length); }); // at once, so the cursor is after the name before the next key
    b?.focus();
    b?.setSelectionRange(from + put.length, from + put.length);
  };
  const onKeys = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (options.length) {
      const step = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
      if (step) { e.preventDefault(); setActive((chosen + step + options.length) % options.length); return; }
      if ((e.key === "Enter" || e.key === "Tab") && !e.shiftKey) { e.preventDefault(); mention(options[chosen].name, at); return; }
      if (e.key === "Escape") { e.preventDefault(); setClosedAt(at); return; }
    }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); send(); }} className={cn("relative rounded-xl border border-input/70 bg-card shadow-md transition-[border-color,box-shadow] focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/25", files.over && "border-ring bg-selected", className)}>
      {options.length > 0 && (
        <ul id={list} role="listbox" aria-label="Bots in this chat" className="absolute bottom-full left-0 z-20 mb-2 max-h-64 w-72 max-w-full overflow-y-auto rounded-lg border bg-card p-1 shadow-lg">
          {options.map((b, n) => (
            <li key={b.name} id={`${list}-${n}`} role="option" aria-selected={n === chosen} ref={n === chosen ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
              onPointerMove={() => setActive(n)} onMouseDown={(e) => e.preventDefault()} onClick={() => mention(b.name, at)}
              className={cn("flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-2", n === chosen && "bg-secondary")}>
              <BotAvatar bot={b} size="sm" />
              <span className="min-w-0 truncate text-sm font-medium">{b.name}</span>
              {b.paused && <span className="ml-auto shrink-0 text-xs text-muted-foreground">Paused</span>}
            </li>
          ))}
        </ul>
      )}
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
          {mentions.map(({ name: n }) => <button key={n} type="button" disabled={disabled} onClick={() => mention(n)} className="min-h-7 max-w-48 truncate rounded-md bg-secondary px-2.5 py-0.5 text-xs font-medium hover:brightness-[0.97] disabled:opacity-50 dark:hover:brightness-110">@{n}</button>)}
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
          onChange={(e) => { setText(e.target.value); setCaret(e.target.selectionStart); setActive(0); if (!e.target.value.includes("@")) setClosedAt(-1); }}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
          onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
          onKeyDown={onKeys}
          aria-autocomplete={mentions.length ? "list" : undefined} aria-controls={options.length ? list : undefined} aria-activedescendant={options.length ? `${list}-${chosen}` : undefined}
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
