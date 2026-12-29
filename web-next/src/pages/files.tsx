import { Copy, Download, FileAudio, FileImage, FileSpreadsheet, FileText, FileVideo, FolderOpen, NotepadText, Pin, Search, SearchX, Trash2, type LucideIcon } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { useNewTask } from "@/components/app/new-task";
import { EmptyState, Page, Rows } from "@/components/app/page";
import { RichText } from "@/components/app/rich-text";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { botOf, deleteFile, pinFile, pinTask, useStore } from "@/data/store";
import type { Resource, StoredFile, Task } from "@/data/types";
import { fileSize, openFile } from "@/lib/api";
import { download, fileName } from "@/lib/download";
import { agoInline } from "@/lib/format";
import { cn } from "@/lib/utils";

/** A stored file, or what a finished task wrote. The last is no file store: it is the task's result. */
type Item = { id: string; kind: Exclude<Kind, "all">; name: string; about: string; find: string; at: string; pinned: boolean; file?: StoredFile; task?: Task };

const KINDS = {
  all: ["All", FileText],
  documents: ["Documents", FileText],
  sheets: ["Spreadsheets", FileSpreadsheet],
  images: ["Images", FileImage],
  videos: ["Videos", FileVideo],
  audio: ["Recordings", FileAudio],
  results: ["Task results", NotepadText],
} as const satisfies Record<string, readonly [string, LucideIcon]>;
type Kind = keyof typeof KINDS;
const kindOf = (mime: string) => (mime.startsWith("image/") ? "images" : mime.startsWith("video/") ? "videos" : mime.startsWith("audio/") ? "audio" : mime === "text/csv" || mime.includes("spreadsheet") ? "sheets" : "documents");

const NEED: Resource[] = ["files", "tasks", "bots"];
const PAGE = 50;
const save = (t: Task) => { download(fileName(t.title), t.result!, "text/markdown"); toast.success("Downloaded", { description: fileName(t.title) }); };
const from = (f: StoredFile, bot: string) => (f.made ? `Made by ${bot}${f.version > 1 ? `, version ${f.version}` : ""}` : f.from_email ? "From an email" : "Attached by you");

export default function Files() {
  const library = useStore((s) => s.library);
  const tasks = useStore((s) => s.tasks);
  const bots = useStore((s) => s.bots);
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState("");
  const [most, setMost] = useState(PAGE);
  const [asking, setAsking] = useState("");
  const newTask = useNewTask();
  const show = params.get("type") ?? "all";
  const kind = show in KINDS ? (show as Kind) : "all";
  const set = (key: string, value: string) => setParams((p) => { const n = new URLSearchParams(p); if (value) n.set(key, value); else n.delete(key); return n; }, { replace: key !== "open" || !value });

  const items = useMemo<Item[]>(() => {
    const kept = (library?.files ?? []).map((f): Item => {
      const bot = botOf(bots, f.bot_id).name;
      const about = from(f, bot);
      return { id: f.id, kind: kindOf(f.mime), name: f.name, about: `${about}, ${fileSize(f.size)}`, find: `${f.name} ${about} ${bot}`, at: f.created_at, pinned: Boolean(f.pinned), file: f };
    });
    const written = tasks.filter((t) => t.status === "done" && t.result).map((t): Item => {
      const bot = botOf(bots, t.bot_id).name;
      return { id: t.id, kind: "results", name: t.title, about: `Written by ${bot}`, find: `${t.title} ${t.request} ${bot}`, at: t.updated_at, pinned: Boolean(t.pinned), task: t };
    });
    return [...kept, ...written].sort((a, b) => Number(b.pinned) - Number(a.pinned) || Date.parse(b.at) - Date.parse(a.at));
  }, [library, tasks, bots]);
  const found = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((i) => words.every((w) => i.find.toLowerCase().includes(w)));
  }, [items, q]);
  const rows = kind === "all" ? found : found.filter((i) => i.kind === kind);

  const open = tasks.find((t) => t.id === params.get("open") && t.result);
  // Keep the last one on screen while the panel slides away.
  const [last, setLast] = useState(open);
  if (open && open !== last) setLast(open);
  const f = open ?? last;

  const pin = (i: Item) => void (i.file ? pinFile(i.id, !i.pinned) : pinTask(i.id, !i.pinned));
  const look = (i: Item) => (i.file ? void openFile(i.id).catch((e: Error) => toast.error(e.message)) : set("open", i.id));

  return (
    <Page title="Files" need={NEED} width="narrow" description="What you attached, what Jarvis made or opened in your email, and what your finished tasks wrote.">
      {items.length === 0 ? <EmptyState icon={FolderOpen} title="Nothing here yet" action={<Button onClick={() => newTask({ text: "Compare three running shoes under ₹8,000 in a table" })}>Ask for a table</Button>}>Files you attach or Jarvis makes are kept here, and so is what a task writes when it finishes.</EmptyState> : (
        <>
          <div className="mb-4 grid gap-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <div className="relative flex-1 basis-56"><Search className="absolute top-3 left-3 size-4 text-muted-foreground" aria-hidden="true" /><Input type="search" value={q} onChange={(e) => { setQ(e.target.value); setMost(PAGE); }} placeholder="Search by name or bot" aria-label="Search files" className="pl-9" /></div>
              {library?.on && <span className="tnum text-muted-foreground">{fileSize(library.used)} {library.space ? `of ${fileSize(library.space)} used` : "used"}</span>}
            </div>
            <div role="group" aria-label="Type" className="-mx-4 flex max-w-[100vw] gap-1 overflow-x-auto px-4 py-1 [scrollbar-width:none] sm:mx-0 sm:px-0">
              {(Object.keys(KINDS) as Kind[]).filter((k) => (k !== "videos" && k !== "audio") || k === kind || items.some((i) => i.kind === k)).map((k) => (
                <button key={k} aria-pressed={k === kind} onClick={() => { set("type", k === "all" ? "" : k); setMost(PAGE); }} className={cn("inline-flex h-9 shrink-0 items-center gap-2 rounded-md px-3 font-medium text-muted-foreground hover:bg-accent hover:text-foreground", k === kind && "bg-secondary text-foreground")}>{KINDS[k][0]}<span className="tnum font-normal text-muted-foreground">{k === "all" ? found.length : found.filter((i) => i.kind === k).length}</span></button>
              ))}
            </div>
          </div>
          {rows.length === 0 ? (
            <EmptyState icon={SearchX} title={q.trim() ? `Nothing matches “${q.trim()}”` : `No ${KINDS[kind][0].toLowerCase()} yet`} action={<Button variant="outline" onClick={() => { setQ(""); set("type", ""); }}>Show everything</Button>}>
              {q.trim() ? "Search looks at names, not at what is inside a file. Try fewer words." : "They will show up here."}
            </EmptyState>
          ) : (
            <Rows>
              {rows.slice(0, most).map((i) => {
                const Icon = KINDS[i.kind][1];
                return (
                  <li key={i.id} className="relative flex flex-wrap items-center gap-x-4 gap-y-2 py-3 pr-3 pl-4 hover:bg-muted">
                    <Icon className="size-5 shrink-0 text-link" aria-hidden="true" />
                    <div className="min-w-0 flex-1 basis-40"><button onClick={() => look(i)} className="block max-w-full truncate text-base font-medium after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring">{i.name}</button><p className="truncate text-muted-foreground">{i.about}, {agoInline(i.at)}</p></div>
                    <div className="relative z-10 flex gap-1">
                      {asking === i.id ? (
                        <><Button size="sm" variant="destructive" onClick={() => void deleteFile(i.id).finally(() => setAsking(""))}>Yes, delete</Button><Button size="sm" variant="ghost" onClick={() => setAsking("")}>Keep it</Button></>
                      ) : (
                        <>
                          <Button size="icon-sm" variant="ghost" aria-pressed={i.pinned} aria-label={`Pin ${i.name}`} title={i.pinned ? "Unpin" : "Pin to the top"} className={cn(i.pinned ? "text-link" : "text-muted-foreground")} onClick={() => pin(i)}><Pin className={cn(i.pinned && "fill-current")} /></Button>
                          {i.task ? <Button size="icon-sm" variant="ghost" aria-label={`Download ${i.name}`} title="Download" onClick={() => save(i.task!)}><Download /></Button>
                            : <Button size="icon-sm" variant="ghost" aria-label={`Delete ${i.name}`} title="Delete" onClick={() => setAsking(i.id)}><Trash2 /></Button>}
                        </>
                      )}
                    </div>
                  </li>
                );
              })}
            </Rows>
          )}
          {rows.length > most && <Button variant="outline" className="mt-4" onClick={() => setMost(most + PAGE)}>Show more</Button>}
        </>
      )}
      <Sheet open={Boolean(open)} onOpenChange={(o) => !o && set("open", "")}>
        <SheetContent className="gap-0 sm:max-w-xl">
          {f && (
            <>
              <SheetHeader className="border-b px-6 py-5"><SheetTitle className="pr-8 text-lg">{f.title}</SheetTitle><SheetDescription>{botOf(bots, f.bot_id).name}, {agoInline(f.updated_at)}. <Link to={`/tasks/${f.id}`} className="font-medium text-link hover:underline">Open its task</Link></SheetDescription></SheetHeader>
              <div className="flex-1 overflow-y-auto px-6 py-6"><RichText text={f.result!} className="text-base" /></div>
              <SheetFooter className="flex-row border-t px-6 py-4"><Button onClick={() => save(f)}><Download />Download</Button><Button variant="ghost" onClick={() => void navigator.clipboard.writeText(f.result!).then(() => toast.success("Copied"), () => toast.error("Your browser blocked copying"))}><Copy />Copy</Button></SheetFooter>
            </>
          )}
        </SheetContent>
      </Sheet>
    </Page>
  );
}
