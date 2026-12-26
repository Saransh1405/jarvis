import { useRef, useState, type ReactNode } from "react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Input } from "@/components/ui/input";
import { Field } from "./field";

type Ask = { title: string; body: ReactNode; yes: string; no?: string; /** Must be typed first. For things that can't be undone and matter a lot. */ type?: string; onYes: () => unknown };

/** const confirm = useConfirm(); confirm.ask({...}); and render {confirm.dialog} */
export function useConfirm() {
  const [open, setOpen] = useState(false);
  const [ask, setAsk] = useState<Ask | null>(null);
  const [typed, setTyped] = useState("");
  const from = useRef<HTMLElement | null>(null);
  return {
    ask: (a: Ask) => {
      from.current = document.activeElement as HTMLElement | null;
      setTyped("");
      setAsk(a);
      setOpen(true);
    },
    dialog: (
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent onCloseAutoFocus={(e) => { if (from.current?.isConnected) { e.preventDefault(); from.current.focus(); } }}>
          <AlertDialogHeader>
            <AlertDialogTitle>{ask?.title}</AlertDialogTitle>
            <AlertDialogDescription>{ask?.body}</AlertDialogDescription>
          </AlertDialogHeader>
          {ask?.type && <Field label={`Type ${ask.type} to confirm`}>{(p) => <Input {...p} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />}</Field>}
          <AlertDialogFooter>
            <AlertDialogCancel>{ask?.no ?? "Cancel"}</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={Boolean(ask?.type) && typed.trim().toLowerCase() !== ask?.type?.toLowerCase()} onClick={() => ask?.onYes()}>{ask?.yes}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    ),
  };
}
