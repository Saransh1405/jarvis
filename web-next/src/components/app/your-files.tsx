import { FileText, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Rows } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { deleteFile, fetchFiles, fileSize, openFile, type FilesInfo, type StoredFile } from "@/lib/api";
import { agoInline } from "@/lib/format";

const madeBy = (f: StoredFile) => (f.made ? `Made by Jarvis${f.version > 1 ? `, version ${f.version}` : ""}, ` : f.from_email ? "From an email, " : "");

/** What you attached in chats, what Jarvis made or opened in an email, and the room it takes. Hidden when this server doesn't keep files. */
export function YourFiles() {
  const [data, setData] = useState<FilesInfo | null>(null);
  const [asking, setAsking] = useState("");
  const fail = (e: unknown) => void toast.error(e instanceof Error ? e.message : "Something went wrong.");
  const load = useCallback(() => fetchFiles().then(setData).catch(fail), []);
  useEffect(() => void load(), [load]);
  const remove = (f: StoredFile) => deleteFile(f.id).then(load).catch(fail).finally(() => setAsking(""));

  if (!data?.on) return null;
  return (
    <section className="mb-10">
      <div className="mb-3 flex items-baseline justify-between gap-4"><h2 className="text-lg font-semibold">Your files</h2><span className="tnum text-muted-foreground">{fileSize(data.used)} {data.space ? `of ${fileSize(data.space)}` : "used"}</span></div>
      {data.files.length === 0 ? <p className="text-muted-foreground">Files you attach, and the ones Jarvis makes or opens in your email, are kept here.</p> : (
        <Rows>
          {data.files.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3 pr-3 pl-4">
              <FileText className="size-5 shrink-0 text-link" aria-hidden="true" />
              <div className="min-w-0 flex-1 basis-40"><button onClick={() => void openFile(f.id).catch(fail)} className="block max-w-full truncate text-base font-medium hover:underline">{f.name}</button><p className="truncate text-muted-foreground">{madeBy(f)}{fileSize(f.size)}, {agoInline(f.created_at)}</p></div>
              {asking === f.id ? (
                <><Button size="sm" variant="destructive" onClick={() => void remove(f)}>Yes, delete</Button><Button size="sm" variant="ghost" onClick={() => setAsking("")}>Keep it</Button></>
              ) : <Button size="icon-sm" variant="ghost" aria-label={`Delete ${f.name}`} onClick={() => setAsking(f.id)}><Trash2 /></Button>}
            </li>
          ))}
        </Rows>
      )}
    </section>
  );
}
