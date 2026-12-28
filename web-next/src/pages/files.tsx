import { Copy, Download, FileText } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { useNewTask } from "@/components/app/new-task";
import { EmptyState, Page, Rows } from "@/components/app/page";
import { YourFiles } from "@/components/app/your-files";
import { RichText } from "@/components/app/rich-text";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { botOf, useStore } from "@/data/store";
import type { Resource, Task } from "@/data/types";
import { download, fileName } from "@/lib/download";
import { agoInline } from "@/lib/format";

const NEED: Resource[] = ["tasks", "bots"];
const save = (t: Task) => { download(fileName(t.title), t.result!, "text/markdown"); toast.success("Downloaded", { description: fileName(t.title) }); };

/** What you attached, what Jarvis made, and what finished tasks wrote. The last is no file store: each one is a task's result. */
export default function Files() {
  const tasks = useStore((s) => s.tasks);
  const bots = useStore((s) => s.bots);
  const files = useMemo(() => tasks.filter((t) => t.status === "done" && t.result).sort((a, b) => b.updated_at.localeCompare(a.updated_at)), [tasks]);
  const [params, setParams] = useSearchParams();
  const newTask = useNewTask();
  const open = files.find((t) => t.id === params.get("open"));
  // Keep the last file on screen while the panel slides away.
  const [last, setLast] = useState(open);
  if (open && open !== last) setLast(open);
  const f = open ?? last;

  return (
    <Page title="Files" need={NEED} width="narrow" description="What you attached, what Jarvis made for you, and what your finished tasks wrote.">
      <YourFiles />
      <h2 className="mb-3 text-lg font-semibold">Written by your tasks</h2>
      {files.length === 0 ? <EmptyState icon={FileText} title="Nothing written yet" action={<Button onClick={() => newTask({ text: "Compare three running shoes under ₹8,000 in a table" })}>Ask for a table</Button>}>When a task finishes, what it wrote lands here for you to read or download.</EmptyState> : (
        <Rows>
          {files.map((t) => (
            <li key={t.id} className="relative flex items-center gap-4 py-3 pr-3 pl-4 hover:bg-muted">
              <FileText className="size-5 shrink-0 text-link" aria-hidden="true" />
              <div className="min-w-0 flex-1"><button onClick={() => setParams({ open: t.id })} className="block max-w-full truncate text-base font-medium after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring">{t.title}</button><p className="truncate text-muted-foreground">{botOf(bots, t.bot_id).name}, {agoInline(t.updated_at)}</p></div>
              <Button size="icon-sm" variant="ghost" className="relative z-10" aria-label={`Download ${t.title}`} onClick={() => save(t)}><Download /></Button>
            </li>
          ))}
        </Rows>
      )}
      <Sheet open={Boolean(open)} onOpenChange={(o) => !o && setParams({}, { replace: true })}>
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
