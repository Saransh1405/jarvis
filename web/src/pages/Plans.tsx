import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { cancelPlan, confirmPayment, fetchBilling, fileSize, startCheckout, type Billing, type PaidPlan, type Plan, type Used } from "../lib/api";
import { num } from "../lib/format";
import { useLoad, useToast } from "../lib/hooks";
import { Bar, Chip, ErrorNote, Loading, Toast } from "../components/ui";

type Paid = { razorpay_payment_id: string; razorpay_signature: string };
type RazorpayWindow = { open: () => void };
declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => RazorpayWindow;
  }
}

const CHECKOUT = "https://checkout.razorpay.com/v1/checkout.js";
const ABOUT: Record<Plan["id"], string> = {
  free: "Try Jarvis with its own AI model.",
  own_key: "Bring your own AI key. Your provider bills you for the AI.",
  pro: "Everything but videos. No API key needed.",
  max: "The highest limits, and videos made for you.",
};

/** Razorpay's payment window. Loaded only when someone is about to pay. */
function loadCheckout(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = CHECKOUT;
    s.onload = () => resolve();
    s.onerror = () => {
      s.remove();
      reject(new Error("The payment window didn’t load. Check your connection and try again."));
    };
    document.head.append(s);
  });
}

const day = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });

export default function Plans() {
  const { data, setData, error, loading, reload } = useLoad(fetchBilling);
  const { toast, show } = useToast();
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<PaidPlan | "cancel" | null>(null);
  const [payError, setPayError] = useState("");
  const [waitingFor, setWaitingFor] = useState<PaidPlan | null>(null);

  // Paid, but the bank hasn't settled the first charge yet: keep checking for two minutes.
  useEffect(() => {
    if (!waitingFor) return;
    let tries = 0;
    const timer = setInterval(() => {
      if (++tries > 24) return setWaitingFor(null);
      fetchBilling()
        .then((b) => {
          setData(b);
          if (b.plan === waitingFor) setWaitingFor(null);
        })
        .catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [waitingFor, setData]);

  const fail = (e: unknown) => setPayError(e instanceof Error ? e.message : "Something went wrong.");

  async function pay(plan: PaidPlan) {
    setBusy(true);
    setAsking(null);
    setPayError("");
    try {
      const [order] = await Promise.all([startCheckout(plan), loadCheckout()]);
      new window.Razorpay!({
        key: order.key_id,
        subscription_id: order.subscription_id,
        name: "Jarvis",
        description: `${order.name} plan, monthly`,
        theme: { color: "#2038d6" },
        handler: (paid: Paid) => {
          confirmPayment(order.subscription_id, paid.razorpay_payment_id, paid.razorpay_signature)
            .then((b) => {
              setData(b);
              if (b.plan === plan) show(`You’re on the ${order.name} plan.`);
              else setWaitingFor(plan);
            })
            .catch((e) => {
              fail(e);
              setWaitingFor(plan);
            })
            .finally(() => setBusy(false));
        },
        modal: { ondismiss: () => setBusy(false) },
      }).open();
    } catch (e) {
      fail(e);
      setBusy(false);
    }
  }

  async function cancel() {
    setBusy(true);
    setPayError("");
    try {
      setData(await cancelPlan());
      show("Your plan won’t renew.");
    } catch (e) {
      fail(e);
    } finally {
      setAsking(null);
      setBusy(false);
    }
  }

  const current = data?.plans.find((p) => p.id === data.plan);

  return (
    <main className="page">
      <Link to="/settings" className="btn quiet" style={{ marginBottom: 22 }}>Settings</Link>
      <h1>Plans</h1>
      <p className="lead">Daily limits restart every night. Paid plans renew monthly until you cancel.</p>
      {loading && !data && <Loading />}
      <ErrorNote text={error} retry={reload} />

      {data && current && (
        <>
          <Today data={data} plan={current} />
          {waitingFor && <p className="preview-note" role="status">Your payment is being confirmed. This can take a minute or two.</p>}
          {payError && <p role="alert" className="error mt">{payError}</p>}

          <div className="grid mt">
            {data.plans.map((p) => (
              <section key={p.id} className="card" style={{ display: "grid", gap: 14 }}>
                <div className="between" style={{ alignItems: "center" }}>
                  <h2>{p.name}</h2>
                  {p.id === data.plan && <Chip tone="done">Your plan</Chip>}
                </div>
                <p style={{ fontFamily: "var(--display)", fontSize: 38, lineHeight: 1, fontWeight: 600 }}>
                  ₹{num(p.price_inr)} <span className="muted" style={{ fontSize: 16, fontFamily: "var(--text)", fontWeight: 400 }}>a month</span>
                </p>
                <p className="muted">{ABOUT[p.id]}</p>
                <ul style={{ margin: 0, paddingLeft: 20 }}>
                  <li>{num(p.messages)} messages a day</li>
                  <li>{p.searches} web searches a day</li>
                  <li>{p.tasks} background {p.tasks === 1 ? "task" : "tasks"} a day, routine runs included</li>
                  <li>{p.routines} routines turned on at once</li>
                  {p.file_mb > 0 && <li>{fileSize(p.space_mb * 1e6)} for your files, up to {p.file_mb} MB each</li>}
                  {p.pages > 0 && <li>Read up to {p.pages} pages of files in one message</li>}
                  {p.images > 0 && <li>{p.images} images made a month</li>}
                  {p.recording_minutes > 0 && <li>{p.recording_minutes} minutes of recordings a month</li>}
                  {p.videos > 0 && <li>{p.videos} videos made a month</li>}
                  {p.browser_hours > 0 && <li>{p.browser_hours} hours a month of bots using websites for you</li>}
                </ul>
                {p.id === "own_key" && <p className="small muted">These limits apply while your key is turned on. On Jarvis’s own model you get the Free limits.</p>}
                {p.id !== "free" && p.id !== data.plan && (
                  asking === p.id ? (
                    <div className="stack">
                      <p className="small">Your {current.name} plan ends as soon as {p.name} starts. Days you haven’t used aren’t refunded.</p>
                      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                        <button className="btn go" disabled={busy} onClick={() => void pay(p.id as PaidPlan)}>Continue to payment</button>
                        <button className="btn quiet" onClick={() => setAsking(null)}>Not now</button>
                      </div>
                    </div>
                  ) : (
                    <button
                      className="btn go"
                      style={{ justifySelf: "start" }}
                      disabled={busy || !data.payments || !!waitingFor}
                      onClick={() => (data.plan === "free" ? void pay(p.id as PaidPlan) : setAsking(p.id as PaidPlan))}
                    >
                      Choose {p.name}
                    </button>
                  )
                )}
              </section>
            ))}
          </div>
          {!data.payments && <p className="muted mt">Payments aren’t set up on this server yet, so paid plans can’t be bought.</p>}

          {data.plan !== "free" && !data.cancelled && (
            <section className="card mt between" style={{ alignItems: "center" }}>
              <div>
                <h2>Cancel plan</h2>
                <p className="muted">
                  {data.payment_failed || !data.renews_at ? "Your plan stops and you move to Free." : `You keep ${current.name} until ${day(data.renews_at)}, then move to Free.`}
                </p>
              </div>
              {asking === "cancel" ? (
                <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <button className="btn danger" disabled={busy} onClick={() => void cancel()}>Yes, cancel</button>
                  <button className="btn quiet" onClick={() => setAsking(null)}>Keep my plan</button>
                </div>
              ) : (
                <button className="btn quiet" disabled={busy} onClick={() => setAsking("cancel")}>Cancel plan</button>
              )}
            </section>
          )}
        </>
      )}
      <Toast text={toast} />
    </main>
  );
}

function Today({ data, plan }: { data: Billing; plan: Plan }) {
  const rows: [string, Used][] = [
    ["Messages", data.today.messages],
    ["Web searches", data.today.searches],
    ["Background tasks", data.today.tasks],
  ];
  return (
    <section className="card mt">
      <div className="between" style={{ alignItems: "center", marginBottom: 14 }}>
        <h2>Today on {plan.name}</h2>
        {data.renews_at && <span className="muted">{data.cancelled ? "Ends" : "Renews"} {day(data.renews_at)}</span>}
      </div>
      {data.payment_failed && <p className="error">Your last payment didn’t go through. Razorpay will try again; check your card or UPI app.</p>}
      {data.own_key_needed && (
        <p style={{ marginBottom: 14 }}>
          You’re on the Free limits because your own key isn’t turned on. <Link to="/settings/models">Turn it on</Link>
        </p>
      )}
      {data.limits_on ? (
        <div style={{ display: "grid", gap: 18, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 200px), 1fr))" }}>
          {rows.map(([label, u]) => (
            <div key={label}>
              <p style={{ marginBottom: 6 }}>
                {label} <span className="muted">{num(u.used)} of {num(u.limit)}</span>
              </p>
              <Bar value={u.used} max={u.limit} color={u.used >= u.limit ? "var(--coral)" : undefined} />
            </div>
          ))}
          {data.images && (
            <div>
              <p style={{ marginBottom: 6 }}>
                Images this month <span className="muted">{num(data.images.used)} of {num(data.images.limit)}</span>
              </p>
              <Bar value={data.images.used} max={data.images.limit} color={data.images.used >= data.images.limit ? "var(--coral)" : undefined} />
            </div>
          )}
          {data.browser && data.browser.limit > 0 && (
            <div>
              <p style={{ marginBottom: 6 }}>
                Browser this month <span className="muted">{num(data.browser.used)} of {num(data.browser.limit)} minutes</span>
              </p>
              <Bar value={data.browser.used} max={data.browser.limit} color={data.browser.used >= data.browser.limit ? "var(--coral)" : undefined} />
            </div>
          )}
        </div>
      ) : (
        <p className="muted">Daily limits are turned off on this server.</p>
      )}
    </section>
  );
}
