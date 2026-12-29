import { FileImage, FileText } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { fileLink, openFile, type FileRef } from "@/lib/api";
import { cn } from "@/lib/utils";

const open = (f: FileRef) => void openFile(f.id).catch((e: Error) => toast.error(e.message));

/** Files to open, beside a message or on a task. show = images appear as pictures, not only by name. */
export function FileChips({ files, label, className, show }: { files?: FileRef[]; label: string; className?: string; show?: boolean }) {
  if (!files?.length) return null;
  return (
    <ul className={cn("flex flex-wrap items-end gap-2", className)} aria-label={label}>
      {files.map((f) => (show && f.mime.startsWith("image/") ? <Picture key={f.id} file={f} /> : <Chip key={f.id} file={f} />))}
    </ul>
  );
}

function Chip({ file }: { file: FileRef }) {
  const Icon = file.mime.startsWith("image/") ? FileImage : FileText;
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
