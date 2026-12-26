import { browserTimezone } from "./api";

/** This device's zone. Older browsers say Asia/Calcutta; it's the same zone under its old name. */
export const HERE = browserTimezone().replace("Asia/Calcutta", "Asia/Kolkata");
const clockIn = (zone: string) => new Date().toLocaleString("en-GB", { timeZone: zone, dateStyle: "short", timeStyle: "short" });
/** True when that zone shows a different time from this device, so a time typed here would mean something else. */
export function otherClock(zone: string): boolean {
  try {
    return clockIn(zone) !== clockIn(HERE);
  } catch {
    return false; // a zone this browser doesn't know; nothing useful to say
  }
}
