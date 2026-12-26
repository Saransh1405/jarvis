import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark" | "system";
const KEY = "jarvis_next_theme";
const listeners = new Set<() => void>();
const system = window.matchMedia("(prefers-color-scheme: dark)");

const read = (): Theme => {
  const t = localStorage.getItem(KEY);
  return t === "light" || t === "dark" ? t : "system";
};
function apply() {
  const t = read();
  const dark = t === "dark" || (t === "system" && system.matches);
  document.documentElement.classList.toggle("dark", dark);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#141211" : "#ffffff");
}
system.addEventListener("change", apply);
apply();

export function setTheme(t: Theme) {
  localStorage.setItem(KEY, t);
  apply();
  listeners.forEach((f) => f());
}
export function useTheme() {
  const theme = useSyncExternalStore((f) => (listeners.add(f), () => void listeners.delete(f)), read);
  return { theme, setTheme };
}
