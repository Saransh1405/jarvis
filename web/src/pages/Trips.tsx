import { useState } from "react";
import { PreviewNote } from "../components/ui";
import { OFFERS, usePreview } from "../lib/preview";

const R = (n: number) => `₹${n.toLocaleString("en-IN")}`;
type Tab = "flight" | "hotel" | "cart" | "booked";

export default function Trips() {
  const { cart, setCart, booked, setBooked, cancelled, setCancelled } = usePreview();
  const [tab, setTab] = useState<Tab>("flight");
  const [paying, setPaying] = useState(false);
  const [asking, setAsking] = useState("");

  const inCart = OFFERS.filter((o) => cart.includes(o.id));
  const total = inCart.reduce((a, o) => a + o.price, 0);
  const suppliers = [...new Set(inCart.map((o) => o.supplier))];
  const toggle = (id: string) => {
    setCart((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
    setPaying(false);
  };

  const tabs: [Tab, string][] = [["flight", "Flights"], ["hotel", "Hotels"], ["cart", `Cart (${cart.length})`], ["booked", "Booked"]];

  return (
    <main className="page">
      <h1>Trips and shopping</h1>
      <p className="lead">I compare options, show every fee in rupees, and fill in the checkouts. Paying always needs your OK.</p>
      <PreviewNote what="Booking" />
      <div className="seg mt" role="group" aria-label="Section">
        {tabs.map(([k, label]) => (
          <button key={k} aria-pressed={tab === k} onClick={() => { setTab(k); setPaying(false); }}>{label}</button>
        ))}
      </div>

      {(tab === "flight" || tab === "hotel") && (
        <div className="stack" style={{ marginTop: 20 }}>
          <p className="muted">{tab === "hotel" ? "Hotels in North and South Goa, 2 guests." : "Fares for 2 people. Bag and cancellation fees included."}</p>
          {OFFERS.filter((o) => o.kind === tab).map((o) => {
            const on = cart.includes(o.id);
            return (
              <section key={o.id} className="card" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "14px 32px" }}>
                <div style={{ flex: "1 1 240px" }}>
                  <h2>{o.title}</h2>
                  <span className="muted">{o.sub}</span>
                </div>
                <div className="small" style={{ flex: "2 1 300px", display: "grid", gap: 2 }}>
                  <span>{o.f1}</span>
                  <span>{o.f2}</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
                  <strong style={{ fontFamily: "var(--display)", fontSize: 26, fontWeight: 600 }}>{R(o.price)}</strong>
                  <button className={on ? "btn ink" : "btn go"} aria-pressed={on} onClick={() => toggle(o.id)}>{on ? "In cart" : "Add to cart"}</button>
                </div>
              </section>
            );
          })}
        </div>
      )}

      {tab === "cart" && (
        <div className="row" style={{ marginTop: 20 }}>
          <section className="card" style={{ flex: "2 1 480px" }}>
            {inCart.length === 0 && <p className="muted">Your cart is empty. Add a flight or a hotel.</p>}
            {suppliers.map((sp) => (
              <div key={sp} style={{ padding: "6px 0 14px" }}>
                <span className="muted">From {sp}</span>
                {inCart.filter((o) => o.supplier === sp).map((o) => (
                  <div key={o.id} className="list-row" style={{ flexWrap: "wrap" }}>
                    <span style={{ flex: "1 1 220px" }}>
                      <strong style={{ fontWeight: 600 }}>{o.title}</strong>
                      <span className="muted small" style={{ display: "block" }}>{o.sub}</span>
                    </span>
                    <span>{R(o.price)}</span>
                    <button className="btn quiet" onClick={() => toggle(o.id)}>Remove</button>
                  </div>
                ))}
              </div>
            ))}
          </section>
          <section className="card" style={{ flex: "1 1 300px" }}>
            <h2>Total</h2>
            <p style={{ margin: "8px 0", fontFamily: "var(--display)", fontSize: 44, lineHeight: 1.1, fontWeight: 600 }}>{R(total)}</p>
            <p className="muted" style={{ marginBottom: 18 }}>I fill in each supplier’s checkout. You approve the payment.</p>
            {inCart.length > 0 && !paying && <button className="btn go" style={{ width: "100%" }} onClick={() => setPaying(true)}>Pay {R(total)}</button>}
            {paying && inCart.length > 0 && (
              <div className="page" style={{ marginTop: 14, padding: 18, borderRadius: 18, outline: "3px solid var(--coral)" }}>
                <p style={{ marginBottom: 14 }}>
                  Pay {R(total)} to {suppliers.length === 1 ? suppliers[0] : `${suppliers.length} suppliers`} with your saved card?
                </p>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button className="btn go" onClick={() => { setBooked((b) => [...b, ...cart]); setCart(() => []); setPaying(false); setTab("booked"); }}>Pay now</button>
                  <button className="btn quiet" onClick={() => setPaying(false)}>Cancel</button>
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      {tab === "booked" && (
        <div className="stack" style={{ marginTop: 20 }}>
          {booked.length === 0 && <p className="muted">Nothing booked yet. Pay for your cart and it shows up here.</p>}
          {OFFERS.filter((o) => booked.includes(o.id)).map((o) => {
            const gone = cancelled.includes(o.id);
            return (
              <section key={o.id} className="card">
                <div className="between" style={{ alignItems: "center" }}>
                  <div style={{ flex: "1 1 240px" }}>
                    <h2>{o.title}</h2>
                    <span className="muted">{o.sub}, {R(o.price)}</span>
                  </div>
                  <span className={`chip ${gone ? "fail" : "done"}`}>{gone ? `Cancelled, ${R(o.price - o.fee)} refunded` : "Booked"}</span>
                  {!gone && asking !== o.id && <button className="btn quiet" onClick={() => setAsking(o.id)}>Cancel</button>}
                </div>
                {asking === o.id && (
                  <div className="page" style={{ marginTop: 16, padding: 18, borderRadius: 18, background: "#ffe7df", display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
                    <p style={{ flex: "1 1 260px" }}>
                      Cancelling costs {o.fee ? R(o.fee) : "nothing"}. You get {R(o.price - o.fee)} back to your card in 5 to 7 days.
                    </p>
                    <div style={{ display: "flex", gap: 8 }}>
                      <button className="btn ink" onClick={() => { setCancelled((c) => [...c, o.id]); setAsking(""); }}>Cancel it</button>
                      <button className="btn quiet" onClick={() => setAsking("")}>Keep it</button>
                    </div>
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
    </main>
  );
}
