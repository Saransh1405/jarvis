import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { clearToken, getToken, setToken, SHOW_HARDCODED_UI } from "./api";

type Auth = { signedIn: boolean; signIn: (token: string) => void; signOut: () => void };

const AuthContext = createContext<Auth>({ signedIn: false, signIn: () => {}, signOut: () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [signedIn, setSignedIn] = useState(() => SHOW_HARDCODED_UI || !!getToken());
  const signIn = useCallback((token: string) => {
    setToken(token);
    setSignedIn(true);
  }, []);
  const signOut = useCallback(() => {
    clearToken();
    setSignedIn(false);
  }, []);
  const value = useMemo(() => ({ signedIn, signIn, signOut }), [signedIn, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
