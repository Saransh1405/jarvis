import { ExternalLink, FileText, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useConfirm } from "@/components/app/confirm";
import { Rows, Section } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { MAIN, refresh, useStore } from "@/data/store";
import { disconnectGoogleFiles, fetchGoogleFiles, removeGoogleFile, setGoogleFileBots, startGoogleFiles, type GoogleFile, type GoogleFiles } from "@/lib/api";

const ON_SERVER = "main"; // the main bot's name there, see python/jarvis_ai/google/drive.py
const why = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong. Try again.");

/** The Google files bots may work with. Nothing shows until the server is set up for them. */
export function GoogleFilesSection() {
  const [list, setList] = useState<GoogleFiles | null>(null);
  const bots = useStore((s) => s.bots);
  const confirm = useConfirm();

  useEffect(() => {
    void refresh("bots");
    // A server from before this, or one without it, has none.
    fetchGoogleFiles().then(setList, () => setList(null));
  }, []);

  if (!list?.configured) return null;
  const pick = () => startGoogleFiles().then((r) => window.location.assign(r.url), (e: unknown) => toast.error(why(e)));
  const change = (call: Promise<GoogleFiles>) => call.then(setList, (e: unknown) => toast.error(why(e)));
  const chosen = (f: GoogleFile) => f.bots.map((b) => (b === ON_SERVER ? MAIN : b));
  const names = (f: GoogleFile) => bots.filter((b) => chosen(f).includes(b.id)).map((b) => b.name).join(", ");
  const toggle = (f: GoogleFile, id: string, on: boolean) => {
    const next = on ? [...chosen(f), id] : chosen(f).filter((x) => x !== id);
    void change(setGoogleFileBots(f.id, next.map((b) => (b === MAIN ? ON_SERVER : b))));
  };
  const disconnect = () => confirm.ask({
    title: "Disconnect your Google files?", body: "Your bots can’t read or change any of them until you pick them again. The files stay in your Drive.", yes: "Disconnect", no: "Keep them",
    onYes: () => void disconnectGoogleFiles().then(() => fetchGoogleFiles().then(setList), (e: unknown) => toast.error(why(e))),
  });

  return (
    <Section title="Google files" className="mt-10">
      <p className="mb-3 text-muted-foreground">Pick the Docs, Sheets, Slides and other files your bots may work with. Jarvis can’t see the rest of your Drive.{list.status === "expired" && " Google ended the connection: pick a file again to reconnect."}</p>
      {list.files.length > 0 && (
        <Rows>
          {list.files.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 p-4">
              <FileText className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
              <div className="min-w-0 flex-1 basis-52"><h3 className="font-medium [overflow-wrap:anywhere]">{f.name}</h3><p className="text-muted-foreground">{f.kind} · {names(f) ? `For ${names(f)}` : "No bot may use it"}</p></div>
              <div className="flex items-center gap-2">
                {f.url && <Button asChild variant="ghost" size="icon"><a href={f.url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${f.name} in Google`}><ExternalLink /></a></Button>}
                <Popover>
                  <PopoverTrigger asChild><Button variant="outline" size="sm">Choose bots</Button></PopoverTrigger>
                  <PopoverContent align="end" className="max-h-72 w-64 overflow-y-auto p-1">
                    {bots.map((b) => (
                      <label key={b.id} className="flex cursor-pointer items-center gap-3 rounded-sm px-3 py-2 hover:bg-muted"><Checkbox checked={chosen(f).includes(b.id)} onCheckedChange={(on) => toggle(f, b.id, on === true)} /><span className="min-w-0 truncate">{b.name}</span></label>
                    ))}
                  </PopoverContent>
                </Popover>
                <Button variant="ghost" size="icon" aria-label={`Remove ${f.name}`} onClick={() => void change(removeGoogleFile(f.id))}><X /></Button>
              </div>
            </li>
          ))}
        </Rows>
      )}
      <div className="mt-3 flex flex-wrap gap-2"><Button size="sm" onClick={() => void pick()}><Plus />Pick files</Button>{list.status && <Button variant="outline" size="sm" onClick={disconnect}>Disconnect</Button>}</div>
      {confirm.dialog}
    </Section>
  );
}
