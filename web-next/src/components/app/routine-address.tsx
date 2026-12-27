import { Check, Copy, KeyRound, Loader } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { newAddress } from "@/data/store";
import type { Routine } from "@/data/types";
import { Field } from "./field";

/** The private address another app calls to start a routine. It can only be seen right after it is made. */
export function RoutineAddress({ routine: r }: { routine: Routine }) {
  const [address, setAddress] = useState("");
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  async function make() {
    setBusy(true);
    const made = await newAddress(r.id);
    setBusy(false);
    if (!made) return;
    setSure(false);
    setCopied(false);
    setAddress(made);
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(address);
      setCopied(true);
    } catch {
      toast.error("Couldn’t copy it", { description: "Select the address and copy it yourself." });
    }
  }

  return (
    <div className="space-y-3 rounded-lg bg-muted p-4">
      {address ? (
        <>
          <Field label="Its private address" hint="Copy it now, because it can’t be shown again. Paste it where your other app asks for a webhook URL. Anyone who has it can start this routine.">{(p) => <Input {...p} readOnly value={address} className="font-mono text-sm" onFocus={(e) => e.target.select()} />}</Field>
          <Button type="button" size="sm" onClick={() => void copy()}>{copied ? <Check /> : <Copy />}{copied ? "Copied" : "Copy address"}</Button>
          <p className="text-muted-foreground">{r.paused ? "While the routine is off, a call doesn’t start it, but you can try the routine on what was sent." : "Send a test from your other app. The routine starts within a few seconds."}</p>
        </>
      ) : sure ? (
        <>
          <p>The old address stops working at once, so you’ll have to paste the new one into your other app.</p>
          <div className="flex flex-wrap gap-2"><Button type="button" size="sm" disabled={busy} onClick={() => void make()}>{busy && <Loader className="animate-spin" />}Make a new one</Button><Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => setSure(false)}>Keep the old one</Button></div>
        </>
      ) : (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <p className="min-w-0 flex-1 basis-48">{r.has_address ? "It has a private address. If you lost it, make a new one." : "Give your other app this routine’s private address."}</p>
          <Button type="button" size="sm" variant={r.has_address ? "outline" : "default"} disabled={busy} onClick={() => (r.has_address ? setSure(true) : void make())}>{busy ? <Loader className="animate-spin" /> : <KeyRound />}{r.has_address ? "Make a new address" : "Get its address"}</Button>
        </div>
      )}
    </div>
  );
}
