import { useCallback, useEffect, useRef, useState } from "react";
import { UnauthorizedError } from "./api";
import { useAuth } from "./auth";

/** Load data once (and on reload()). Signs the user out on a 401. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const { signOut } = useAuth();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setData(await loadRef.current());
      setError("");
    } catch (e) {
      if (e instanceof UnauthorizedError) signOut();
      else setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data, setData, error, loading, reload };
}

export function useToast() {
  const [text, setText] = useState("");
  useEffect(() => {
    if (!text) return;
    const t = setTimeout(() => setText(""), 3200);
    return () => clearTimeout(t);
  }, [text]);
  return { toast: text, show: setText };
}
