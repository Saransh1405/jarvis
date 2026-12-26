import { ChevronDown } from "lucide-react";

const zones = (() => {
  const list = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  return [...new Set([...list.map((z) => z.replace("Asia/Calcutta", "Asia/Kolkata")), "Asia/Kolkata", "UTC"])].sort();
})();
/** A native list: hundreds of zones scroll and search better that way, above all on phones. */
export function TimeZoneSelect({ value, onChange, ...p }: { value: string; onChange: (z: string) => void; id?: string; "aria-describedby"?: string; "aria-invalid"?: boolean }) {
  return <span className="relative block w-full max-w-72"><select {...p} value={value} onChange={(e) => onChange(e.target.value)} className="h-10 w-full appearance-none rounded-md border border-input bg-card pr-9 pl-3 outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50">{(zones.includes(value) ? zones : [value, ...zones]).map((z) => <option key={z} value={z}>{z.replace(/_/g, " ").replace("/", ", ")}</option>)}</select><ChevronDown aria-hidden="true" className="pointer-events-none absolute top-3 right-3 size-4 text-muted-foreground" /></span>;
}
