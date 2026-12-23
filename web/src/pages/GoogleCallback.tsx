import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { finishGoogle, UnauthorizedError } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ErrorNote, Loading } from "../components/ui";

/** Google sends the browser back here with a one-time code, which the signed-in user hands to the backend. */
export default function GoogleCallback() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { signOut } = useAuth();
  const [error, setError] = useState("");
  const sent = useRef(false); // the code works once, and effects run twice in development

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) {
      setError(params.get("error") === "access_denied" ? "You didn’t allow access, so nothing was connected." : "Google didn’t finish signing you in.");
      return;
    }
    finishGoogle(code, state)
      .then(() => navigate("/apps", { replace: true }))
      .catch((e) => {
        if (e instanceof UnauthorizedError) signOut();
        else setError(e instanceof Error ? e.message : "Couldn’t finish connecting Google.");
      });
  }, [params, navigate, signOut]);

  return (
    <main className="page">
      <h1>{error ? "Google isn’t connected" : "Connecting Google"}</h1>
      {error ? (
        <div className="mt">
          <ErrorNote text={error} />
          <Link to="/apps" className="btn go" style={{ marginTop: 16 }}>Back to Apps</Link>
        </div>
      ) : (
        <Loading label="Connecting Google" />
      )}
    </main>
  );
}
