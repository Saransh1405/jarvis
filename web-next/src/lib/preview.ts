// Only for VITE_SHOW_HARDCODED_UI=true: the pretend server, plus a way to see each screen loading, failing or empty.
import { hardcodedFetch } from "./hardcoded";
import { previewMode } from "./preview-mode";

const LISTS = ["conversations", "memories", "skills", "notifications", "reports", "reminders", "suggestions", "tasks"];

export async function previewFetch(path: string, init: RequestInit = {}): Promise<Response> {
  if ((init.method ?? "GET") !== "GET") return hardcodedFetch(path, init);
  const mode = previewMode();
  if (mode === "loading") return new Promise(() => {});
  if (mode === "error") throw new Error("Couldn’t reach Jarvis. Check your connection and try again.");
  const res = await hardcodedFetch(path, init);
  if (mode === "sample") return res;
  const area = new URL(path, location.origin).pathname.replace("/api/v1/", "").split("/");
  if (area.length === 1 && LISTS.includes(area[0]!)) return Response.json([]);
  if (area.length === 1 && area[0] === "files") return Response.json({ ...((await res.json()) as object), used: 0, files: [] });
  if (area[0] === "bots") return Response.json(((await res.json()) as { is_main: boolean }[]).filter((b) => b.is_main));
  return res;
}
