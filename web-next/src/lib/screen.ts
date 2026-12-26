import { useEffect, useSyncExternalStore } from "react";
import { startOver, useNeed, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import { useSignedIn } from "./auth";
import { previewMode, setMode, type PreviewMode } from "./preview-mode";

/** With sample data, the account menu can show how screens look while loading, failing or empty. */
const listeners = new Set<() => void>();
export function setPreviewMode(next: PreviewMode) {
  setMode(next);
  startOver();
  listeners.forEach((f) => f());
}
export const usePreviewMode = () => useSyncExternalStore((f) => (listeners.add(f), () => void listeners.delete(f)), previewMode);

/** Loads what a screen shows and says how that's going. */
export function useScreen(need: readonly Resource[]) {
  const n = useNeed(need);
  return { ...n, retry: () => (previewMode() === "error" ? setPreviewMode("sample") : n.retry()) };
}

/** The tab says how many things need you, so you can see it from another tab. */
export function useTitle(title: string) {
  const signedIn = useSignedIn();
  const waiting = useStore((s) => s.tasks).filter((t) => signedIn && t.status === "waiting").length;
  useEffect(() => {
    document.title = `${waiting ? `(${waiting}) ` : ""}${title === "Jarvis" ? title : `${title} | Jarvis`}`;
  }, [title, waiting]);
}
