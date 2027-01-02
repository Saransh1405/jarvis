import { Loader } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { BareFrame } from "@/components/app/bare-frame";
import { Button } from "@/components/ui/button";
import { appBeingConnected, finishApp, finishGoogle, finishGoogleFiles, finishOwnApp, ownAppBeingConnected } from "@/lib/api";
import { settingUp } from "@/lib/setup";
import { useTitle } from "@/lib/screen";

/** Google, and apps such as GitHub, send people back here with a one-time code. */
export default function ConnectCallback() {
  const { app = "google" } = useParams();
  const [name] = useState(() => (app === "google" ? "Google" : app === "google-files" ? "Google files" : appBeingConnected()));
  useTitle(`Connecting ${name}`);
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const sent = useRef(false); // the code works once, and effects run twice in development
  const back = settingUp() ? "/welcome?step=2" : "/apps";

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    const code = params.get("code");
    const state = params.get("state");
    if (!code || !state) return setError(params.get("error") === "access_denied" ? "You didn’t allow access, so nothing was connected." : `${name} didn’t finish signing you in. Try again.`);
    const files = (params.get("picked_file_ids") ?? "").split(",").filter(Boolean);
    (app === "google" ? finishGoogle(code, state) : app === "google-files" ? finishGoogleFiles(code, state, files) : app === "own" ? finishOwnApp(ownAppBeingConnected(), code, state) : finishApp(app, code, state)).then(
      () => { toast.success(app === "google-files" ? (files.length ? `Added ${files.length} file${files.length === 1 ? "" : "s"}` : "No file was picked") : app === "own" ? `${name} is connected. Now choose its tools.` : `${name} is connected`); navigate(back, { replace: true }); },
      (e: unknown) => setError(e instanceof Error ? e.message : `Couldn’t finish connecting ${name}.`),
    );
  }, [app, name, params, navigate, back]);

  return (
    <BareFrame>
      {error ? (
        <div role="alert"><h1 className="text-2xl font-semibold tracking-[-0.022em]">{name} isn’t connected</h1><p className="mt-1.5 text-base text-muted-foreground">{error}</p><Button asChild className="mt-7"><Link to={back} replace>{back === "/apps" ? "Back to Apps" : "Back to setup"}</Link></Button></div>
      ) : <p role="status" className="flex items-center gap-3 text-base"><Loader className="size-5 animate-spin" aria-hidden="true" />Connecting {name}</p>}
    </BareFrame>
  );
}
