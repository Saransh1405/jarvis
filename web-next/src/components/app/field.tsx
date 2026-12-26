import { useEffect, useId, useState, type ReactNode } from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";

type Wired = { id: string; "aria-describedby": string | undefined; "aria-invalid": boolean | undefined };
/** A label, its control, a hint and an error, all joined up for screen readers. */
export function Field({ label, hint, error, children, className }: { label: string; hint?: ReactNode; error?: string; children: (p: Wired) => ReactNode; className?: string }) {
  const id = useId();
  return (
    <div className={cn("grid gap-1.5", className)}>
      <Label htmlFor={id}>{label}</Label>
      {children({ id, "aria-describedby": error || hint ? `${id}-note` : undefined, "aria-invalid": error ? true : undefined })}
      {error ? <p id={`${id}-note`} role="alert" className="text-destructive">{error}</p> : hint ? <p id={`${id}-note`} className="text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

/** One setting per row: what it is on the left, the control on the right. */
export function SettingRow({ label, hint, children }: { label: string; hint?: ReactNode; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2.5 p-4">
      <div className="min-w-0 flex-1 basis-52">
        <label htmlFor={id} className="font-medium">{label}</label>
        {hint && <p className="mt-0.5 max-w-[56ch] text-muted-foreground">{hint}</p>}
      </div>
      {children(id)}
    </div>
  );
}
export function SwitchRow({ label, hint, checked, onChange, disabled }: { label: string; hint?: ReactNode; checked: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  return <SettingRow label={label} hint={hint}>{(id) => <Switch id={id} checked={checked} onCheckedChange={onChange} disabled={disabled} />}</SettingRow>;
}

/** Saves when you leave the field, so half-typed times are never sent. */
export function TimeInput({ value, onSave, ...p }: { value: string; onSave: (v: string) => void; id: string; "aria-describedby"?: string; "aria-invalid"?: boolean }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return <Input {...p} type="time" className="w-36" value={draft} onChange={(e) => setDraft(e.target.value)} onBlur={() => (draft && draft !== value ? onSave(draft) : setDraft(value))} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />;
}

type PickProps = { value: string; onChange: (v: string) => void; options: readonly (readonly [value: string, label: ReactNode])[]; className?: string; id?: string; "aria-label"?: string; "aria-describedby"?: string };
export function Pick({ value, onChange, options, className, "aria-invalid": _, ...rest }: PickProps & { "aria-invalid"?: boolean }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className={className} {...rest}><SelectValue /></SelectTrigger>
      <SelectContent>{options.map(([v, label]) => <SelectItem key={v} value={v}>{label}</SelectItem>)}</SelectContent>
    </Select>
  );
}
