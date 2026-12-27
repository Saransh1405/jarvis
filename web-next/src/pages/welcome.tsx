import { Check, Loader } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { BareFrame } from "@/components/app/bare-frame";
import { appIcon, ConnectButton, useConnect } from "@/components/app/connect";
import { Field, SwitchRow, TimeInput } from "@/components/app/field";
import { TimeZoneSelect } from "@/components/app/time-zone";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { updateSettings, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import { useScreen, useTitle } from "@/lib/screen";
import { finishSetup } from "@/lib/setup";
import { cn } from "@/lib/utils";

const STEPS = ["About you", "Morning brief", "Your apps"];
const NEED: Resource[] = ["settings", "connections"];
export default function Welcome() {
  useTitle("Set up Jarvis");
  const s = useStore((x) => x.settings);
  const apps = useStore((x) => x.connections);
  const [params] = useSearchParams();
  const [step, setStep] = useState(params.get("step") === "2" ? 2 : 0); // back from Google
  const { status, error: problem, retry } = useScreen(NEED);
  const connect = useConnect();
  const [busy, setBusy] = useState(false);
  const [typed, setName] = useState<string | null>(null);
  const name = typed ?? s.name;
  const [error, setError] = useState("");
  const navigate = useNavigate();
  const next = async () => {
    if (step === 0) {
      if (!name.trim()) return setError("Tell Jarvis what to call you.");
      setBusy(true);
      const ok = await updateSettings({ name: name.trim() });
      setBusy(false);
      if (!ok) return;
    }
    if (step < 2) return setStep(step + 1);
    finishSetup();
    navigate("/home", { replace: true });
  };
  return (
    <BareFrame>
      <div className="mb-7" role="group" aria-label={`Step ${step + 1} of 3: ${STEPS[step]}`}><div className="flex gap-1.5">{STEPS.map((x, i) => <span key={x} className={cn("h-1.5 flex-1 rounded-full transition-colors duration-300", i <= step ? "bg-primary" : "bg-secondary")} />)}</div><p className="mt-2.5 text-muted-foreground">Step {step + 1} of 3</p></div>
      {status === "error" && <div role="alert" className="mb-6 flex flex-wrap items-center gap-3 rounded-md bg-destructive-soft p-3.5"><p className="min-w-0 flex-1 basis-48">{problem}</p><Button size="sm" variant="outline" onClick={retry}>Try again</Button></div>}
      <form noValidate onSubmit={(e) => { e.preventDefault(); void next(); }}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={step} initial={{ opacity: 0, x: 14 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -14 }} transition={{ duration: 0.18 }} className="min-h-72">
            {step === 0 && (
              <><h1 className="text-2xl font-semibold tracking-[-0.022em]">What should Jarvis call you?</h1><div className="mt-6 grid gap-5"><Field label="Name" error={error}>{(p) => <Input {...p} autoFocus autoComplete="given-name" value={name} onChange={(e) => { setName(e.target.value); setError(""); }} />}</Field><Field label="Time zone" hint="Reminders follow this clock.">{(p) => <TimeZoneSelect {...p} value={s.timezone} onChange={(timezone) => void updateSettings({ timezone })} />}</Field></div></>
            )}
            {step === 1 && (
              <><h1 className="text-2xl font-semibold tracking-[-0.022em]">Start the day with a short brief?</h1><p className="mt-1.5 text-muted-foreground">Your reminders, meetings and anything waiting for you, in one message.</p><div className="mt-6 divide-y rounded-lg border"><SwitchRow label="Send me a morning brief" checked={s.brief_enabled} onChange={(brief_enabled) => void updateSettings({ brief_enabled })} />{s.brief_enabled && <div className="p-4"><Field label="Time">{(p) => <TimeInput {...p} value={s.brief_time} onSave={(brief_time) => void updateSettings({ brief_time })} />}</Field></div>}</div></>
            )}
            {step === 2 && (
              <><h1 className="text-2xl font-semibold tracking-[-0.022em]">Connect what you use</h1><p className="mt-1.5 text-muted-foreground">Optional. Jarvis asks before it sends or books anything, and you can disconnect at any time.</p><ul className="mt-6 divide-y rounded-lg border">{apps.map((c) => { const Icon = appIcon(c.id); return <li key={c.id} className="flex items-center gap-3.5 p-4"><Icon className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" /><span className="min-w-0 flex-1"><span className="block font-medium">{c.name}</span><span className="block text-xs text-muted-foreground">{c.about}</span></span>{c.connected && !c.expired ? <span className="flex items-center gap-1.5 text-success"><Check className="size-4" aria-hidden="true" />Connected</span> : <ConnectButton c={c} onClick={() => connect.ask(c.id)} />}</li>; })}</ul></>
            )}
          </motion.div>
        </AnimatePresence>
        <div className="mt-8 flex justify-between gap-2">{step > 0 ? <Button type="button" variant="ghost" onClick={() => setStep(step - 1)}>Back</Button> : <span />}<Button type="submit" disabled={busy || status === "loading"}>{(busy || status === "loading") && <Loader className="animate-spin" />}{step < 2 ? "Continue" : "Go to Jarvis"}</Button></div>
      </form>
      {connect.dialog}
    </BareFrame>
  );
}
