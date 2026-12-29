import { useCallback, useEffect, useRef, useState } from "react";
import { canRead, deleteFile, fetchFiles, fileAccept, fileSize, fileType, isRecording, uploadFile, type FileRef, type StoredFile } from "./api";

/** One file next to the message box. ref = it has arrived and can be sent. doing = what is happening to it until then. */
export type Attachment = { key: number; name: string; doing?: string; ref?: FileRef; error?: string };

export const MOST_ATTACHED = 5; // the same as MAX_ATTACHED in python/jarvis_ai/files/service.py
let made = 0;

/** Files waiting to go with the next message, or into a routine: chosen, pasted, or dropped anywhere on the page. taken = how many are there already. */
export function useAttachments(wanted = true, taken = 0) {
  const [items, setItems] = useState<Attachment[]>([]);
  const [on, setOn] = useState(false);
  const [recordings, setRecordings] = useState(false);
  const [stored, setStored] = useState<StoredFile[]>([]);
  const [over, setOver] = useState(false);
  const largest = useRef(0);
  const uploads = useRef(new Map<number, AbortController>());
  const held = useRef(items);
  held.current = items;

  useEffect(() => {
    fetchFiles().then((f) => { largest.current = f.largest; setRecordings(Boolean(f.recordings)); setStored(f.files); setOn(wanted && f.on); }).catch(() => {}); // chat works without files
  }, [wanted]);
  useEffect(() => () => uploads.current.forEach((u) => u.abort()), []);

  const add = useCallback((files: Iterable<File>) => {
    let room = MOST_ATTACHED - taken - held.current.length;
    for (const file of files) {
      const mime = fileType(file, recordings);
      const key = ++made;
      const set = (part: Partial<Attachment>) => setItems((l) => l.map((a) => (a.key === key ? { ...a, ...part } : a)));
      const problem = room-- < 1 ? `You can attach up to ${MOST_ATTACHED} files at a time.`
        : /\.(doc|xls|ppt)$/i.test(file.name) ? "That’s an older Office format. Save it as .docx, .xlsx or .pptx and attach that."
        : !mime ? canRead(recordings)
        : file.size > largest.current ? `Files can be up to ${fileSize(largest.current)} on your plan.` : "";
      setItems((l) => [...l, { key, name: file.name || "File", doing: "Uploading…", ...(problem ? { error: problem } : {}) }]);
      if (problem) continue;
      const stop = new AbortController();
      uploads.current.set(key, stop);
      uploadFile(file, mime, stop.signal, () => isRecording(mime) && set({ doing: mime.startsWith("video/") ? "Watching it. Long ones take a few minutes…" : "Listening to it. Long ones take a few minutes…" }))
        .then((ref) => set({ ref }))
        .catch((e) => !stop.signal.aborted && set({ error: e instanceof Error ? e.message : "The upload didn’t work. Try again." }))
        .finally(() => uploads.current.delete(key));
    }
  }, [recordings, taken]);

  const remove = (a: Attachment) => {
    uploads.current.get(a.key)?.abort();
    if (a.ref) deleteFile(a.ref.id).catch(() => {}); // unsent files are deleted after a day anyway
    setItems((l) => l.filter((x) => x.key !== a.key));
  };

  useEffect(() => {
    if (!on) return;
    const hasFiles = (e: DragEvent) => Boolean(e.dataTransfer?.types.includes("Files"));
    const drag = (e: DragEvent) => { if (hasFiles(e)) { e.preventDefault(); setOver(true); } };
    const leave = (e: DragEvent) => { if (!e.relatedTarget) setOver(false); };
    const drop = (e: DragEvent) => { if (hasFiles(e)) { e.preventDefault(); setOver(false); add(e.dataTransfer!.files); } };
    const paste = (e: ClipboardEvent) => { if (e.clipboardData?.files.length) { e.preventDefault(); add(e.clipboardData.files); } };
    window.addEventListener("dragover", drag);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    window.addEventListener("paste", paste);
    return () => {
      window.removeEventListener("dragover", drag);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
      window.removeEventListener("paste", paste);
    };
  }, [on, add]);

  const ready = items.flatMap((a) => (a.ref ? [a.ref] : []));
  return {
    /** Whether this server keeps files. */
    on,
    /** For the file picker. */
    accept: fileAccept(recordings),
    /** Whether this server can listen, also where files can't be attached. */
    recordings,
    /** What is in Files already, newest first. */
    stored,
    items, over, add, remove, ready,
    uploading: items.some((a) => !a.ref && !a.error),
    clear: () => setItems([]),
    /** Put them back after a message that couldn't be sent. */
    restore: (refs: FileRef[]) => setItems((l) => [...refs.map((ref) => ({ key: ++made, name: ref.name, ref })), ...l]),
  };
}

/** What to say when files are sent without words. */
export const aboutFiles = (files: FileRef[]) => `I’ve attached ${files.map((f) => f.name).join(" and ")}.`;
