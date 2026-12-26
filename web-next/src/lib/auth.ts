import { useSyncExternalStore } from "react";
import { authRequest, clearToken, getToken, setToken, whenSignedOut, type AuthMode } from "./api";

const EMAIL = "jarvis_email"; // the server doesn't send it back, so this device keeps it for the account menu
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((f) => f());

export const savedEmail = () => localStorage.getItem(EMAIL) ?? "";
export async function signIn(mode: AuthMode, email: string, password: string) {
  setToken(await authRequest(mode, email, password));
  localStorage.setItem(EMAIL, email);
  changed();
}
export function signOut() {
  if (!getToken()) return;
  clearToken();
  localStorage.removeItem(EMAIL);
  changed();
}
whenSignedOut(signOut);
// Signing in or out in another tab counts here too.
window.addEventListener("storage", (e) => { if (e.key === null || e.key.endsWith("token")) changed(); });

export const onAuthChange = (f: () => void) => { listeners.add(f); return () => void listeners.delete(f); };
export const useSignedIn = () => useSyncExternalStore(onAuthChange, () => getToken() !== null);
