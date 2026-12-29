import { FileAudio, FileImage, FileText, FileVideo } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ApiError, fileLink, openFile, type FileRef } from "@/lib/api";
import { cn } from "@/lib/utils";

const open = (f: FileRef) => void openFile(f.id).catch((e: Error) => toast.error(e.message));

/** Files to open, beside a message or on a task. show = images and videos appear as they are, not only by name. */
export function FileChips({ files, label, className, show }: { files?: FileRef[]; label: string; className?: string; show?: boolean }) {
  if (!files?.length) return null;
  return (
    <ul className={cn("flex flex-wrap items-end gap-2", className)} aria-label={label}>
      {files.map((f) => {
        const As = show && f.mime.startsWith("image/") ? Picture : show && f.mime.startsWith("video/") ? Video : Chip;
        return <As key={f.id} file={f} />;
      })}
    </ul>
  );
}

function Chip({ file }: { file: FileRef }) {
  const Icon = ({ image: FileImage, audio: FileAudio, video: FileVideo } as Record<string, typeof FileText>)[file.mime.split("/")[0]!] ?? FileText;
  return <li className="min-w-0"><Button size="sm" variant="outline" className="max-w-64" onClick={() => open(file)}><Icon /><span className="truncate">{file.name}</span></Button></li>;
}

function Picture({ file }: { file: FileRef }) {
  const [src, setSrc] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let gone = false;
    fileLink(file.id).then((url) => { if (!gone) setSrc(url); }, () => { if (!gone) setFailed(true); });
    return () => { gone = true; };
  }, [file.id]);
  if (failed) return <Chip file={file} />;
  return (
    <li className="min-w-0">
      <button onClick={() => open(file)} aria-label={`Open ${file.name}`} className="block overflow-hidden rounded-xl border bg-muted">
        {src ? <img src={src} alt={file.name} onError={() => setFailed(true)} className="max-h-96 min-h-24 min-w-24 max-w-full object-contain" /> : <span className="block size-64 max-w-full animate-pulse" />}
      </button>
    </li>
  );
}

const AGAIN_MS = 5000;

/** A video Jarvis made. It takes minutes, so until it is there this asks again and again. */
function Video({ file }: { file: FileRef }) {
  const [src, setSrc] = useState("");
  const [state, setState] = useState<"making" | "ready" | "gone" | "failed">("ready");
  const [tries, setTries] = useState(0);
  const at = useRef(0);
  useEffect(() => {
    let timer = 0;
    let stopped = false;
    const ask = () => fileLink(file.id).then(
      (url) => { if (!stopped) { setSrc(url); setState("ready"); } },
      (e) => {
        if (stopped) return;
        const status = e instanceof ApiError ? e.status : 0;
        if (status === 404) return setState("gone");
        if (status === 409) setState("making");
        else if (status) return setState("failed");
        timer = window.setTimeout(ask, AGAIN_MS); // also after a lost connection
      },
    );
    void ask();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [file.id, tries]);
  if (state === "failed") return <Chip file={file} />;
  if (state === "gone") return <li className="rounded-xl border bg-muted px-4 py-3 text-muted-foreground">“{file.name}” isn’t here. It couldn’t be made, or it was deleted.</li>;
  if (state === "making" || !src) {
    return (
      <li className="grid aspect-video w-full max-w-md place-items-center rounded-xl border bg-muted p-6 text-center" role="status">
        <span className="animate-pulse text-muted-foreground motion-reduce:animate-none">{state === "making" ? `Making “${file.name}”. This takes a few minutes, and you can leave this page.` : ""}</span>
      </li>
    );
  }
  return (
    <li className="min-w-0">
      {/* A link works for 10 minutes. After that a new one carries on from the same place. */}
      <video
        src={src} controls playsInline preload="metadata" aria-label={file.name} className="max-h-[32rem] max-w-full rounded-xl border bg-black"
        onTimeUpdate={(e) => { at.current = e.currentTarget.currentTime; }}
        onLoadedMetadata={(e) => { if (at.current) e.currentTarget.currentTime = at.current; }}
        onError={() => (tries < 3 ? setTries(tries + 1) : setState("failed"))}
      />
    </li>
  );
}
