import { FolderOpen, Paperclip, X } from "lucide-react";
import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import type { SkillFile } from "@/lib/api";
import { MOST_ATTACHED, type useAttachments } from "@/lib/attachments";
import { cn } from "@/lib/utils";

type Props = { kept: SkillFile[]; onKept: (files: SkillFile[]) => void; uploads: ReturnType<typeof useAttachments> };

/** The files a routine brings along each time. kept = already in Files, so taking one out here doesn't delete it. */
export function SkillFiles({ kept, onKept, uploads }: Props) {
  const picker = useRef<HTMLInputElement>(null);
  const full = kept.length + uploads.items.length >= MOST_ATTACHED;
  const others = uploads.stored.filter((f) => !kept.some((k) => k.id === f.id) && !uploads.ready.some((r) => r.id === f.id)).slice(0, 30);
  if (!uploads.on && !kept.length) return null;
  const row = (key: string | number, name: string, note: string, bad: boolean, remove: () => void) => (
    <li key={key} className={cn("flex items-center gap-2 rounded-md bg-muted py-1.5 pr-1.5 pl-3", bad && "bg-destructive-soft")}>
      <span className="min-w-0 flex-1"><span className="block truncate font-medium">{name}</span><span role="status" className="block text-xs text-muted-foreground empty:hidden">{note}</span></span>
      <Button type="button" size="icon-xs" variant="ghost" aria-label={`Take out ${name}`} onClick={remove}><X /></Button>
    </li>
  );
  return (
    <div role="group" aria-labelledby="skill-files" className="grid grid-cols-1 gap-1.5">
      <p id="skill-files" className="font-medium">Files it needs</p>
      <p className="text-xs text-muted-foreground">Such as a template or a price list. It reads them on every run. Up to {MOST_ATTACHED}.</p>
      {kept.length + uploads.items.length > 0 && (
        <ul className="mt-1 grid grid-cols-1 gap-2">
          {kept.map((f) => row(f.id, f.name, f.missing ? "This was deleted in Files. Take it out or add it again." : "", Boolean(f.missing), () => onKept(kept.filter((k) => k.id !== f.id))))}
          {uploads.items.map((a) => row(a.key, a.name, a.error ?? (a.ref ? "" : a.doing ?? ""), Boolean(a.error), () => uploads.remove(a)))}
        </ul>
      )}
      {uploads.on && (
        <div className="mt-1 flex flex-wrap gap-2">
          <input ref={picker} type="file" multiple hidden accept={uploads.accept} onChange={(e) => { uploads.add([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <Button type="button" size="sm" variant="outline" disabled={full} onClick={() => picker.current?.click()}><Paperclip />Upload</Button>
          {others.length > 0 && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild><Button type="button" size="sm" variant="outline" disabled={full}><FolderOpen />Choose from Files</Button></DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="max-h-72 max-w-80 overflow-y-auto">
                {others.map((f) => <DropdownMenuItem key={f.id} onSelect={() => onKept([...kept, { id: f.id, name: f.name, mime: f.mime }])}><span className="truncate">{f.name}</span></DropdownMenuItem>)}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
      )}
    </div>
  );
}
