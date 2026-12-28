import { FileText } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { openFile, type FileRef } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Files to open, beside a message or on a task. */
export function FileChips({ files, label, className }: { files?: FileRef[]; label: string; className?: string }) {
  if (!files?.length) return null;
  return (
    <ul className={cn("flex flex-wrap gap-2", className)} aria-label={label}>
      {files.map((f) => (
        <li key={f.id} className="min-w-0"><Button size="sm" variant="outline" className="max-w-64" onClick={() => void openFile(f.id).catch((e: Error) => toast.error(e.message))}><FileText /><span className="truncate">{f.name}</span></Button></li>
      ))}
    </ul>
  );
}
