import { Eye, EyeOff, Loader } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { BareFrame } from "@/components/app/bare-frame";
import { Field } from "@/components/app/field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SHOW_HARDCODED_UI } from "@/lib/api";
import { signIn } from "@/lib/auth";
import { finishSetup, startSetup } from "@/lib/setup";
import { useTitle } from "@/lib/screen";

const goodEmail = (e: string) => /^\S+@\S+\.\S+$/.test(e);
export default function Auth({ mode }: { mode: "signin" | "signup" }) {
  const isNew = mode === "signup";
  useTitle(isNew ? "Create your account" : "Sign in");
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<{ email?: string; password?: string; form?: string }>({});

  async function submit(e: FormEvent) {
    e.preventDefault();
    const found = { email: goodEmail(email.trim()) ? undefined : "Enter your full email address, like you@example.com.", password: !password ? "Enter your password." : isNew && password.length < 8 ? "Use at least 8 characters." : undefined };
    setErrors(found);
    if (found.email || found.password) return;
    setBusy(true);
    try {
      if (isNew) startSetup();
      await signIn(isNew ? "signup" : "login", email.trim(), password);
      navigate(isNew ? "/welcome" : "/home", { replace: true });
    } catch (err) {
      if (isNew) finishSetup();
      setErrors({ form: err instanceof Error ? err.message : "Something went wrong. Try again." });
      setBusy(false);
    }
  }
  return (
    <BareFrame>
      <h1 className="text-2xl font-semibold tracking-[-0.022em]">{isNew ? "Create your account" : "Sign in to Jarvis"}</h1>
      <p className="mt-1.5 text-muted-foreground">{isNew ? "Free to start. No card needed." : "Good to see you again."}</p>
      <form onSubmit={submit} noValidate className="mt-7 grid gap-5">
        {errors.form && <p role="alert" className="rounded-md bg-destructive-soft p-3.5">{errors.form}</p>}
        <Field label="Email" error={errors.email}>{(p) => <Input {...p} type="email" autoFocus autoComplete="email" value={email} onChange={(e) => { setEmail(e.target.value); setErrors({ ...errors, email: undefined }); }} />}</Field>
        <Field label="Password" error={errors.password} hint={isNew ? "At least 8 characters." : undefined}>{(p) => (
          <div className="relative"><Input {...p} type={shown ? "text" : "password"} className="pr-11" autoComplete={isNew ? "new-password" : "current-password"} value={password} onChange={(e) => { setPassword(e.target.value); setErrors({ ...errors, password: undefined }); }} /><button type="button" aria-label={shown ? "Hide password" : "Show password"} onClick={() => setShown(!shown)} className="absolute top-1 right-1 grid size-8 place-items-center rounded-sm text-muted-foreground hover:bg-accent">{shown ? <EyeOff className="size-4" /> : <Eye className="size-4" />}</button></div>
        )}</Field>
        <Button type="submit" size="lg" disabled={busy}>{busy && <Loader className="animate-spin" />}{isNew ? "Create account" : "Sign in"}</Button>
      </form>
      <p className="mt-5 flex flex-wrap justify-between gap-2">{isNew ? <span>Already have an account? <Link to="/signin" className="font-medium text-link hover:underline">Sign in</Link></span> : <span>New here? <Link to="/signup" className="font-medium text-link hover:underline">Create an account</Link></span>}</p>
      {SHOW_HARDCODED_UI && <p className="mt-7 border-t pt-5 text-xs text-muted-foreground">Sample data is on, so any email and made-up password works.</p>}
    </BareFrame>
  );
}
