import { confirmPayment, startCheckout, type Billing, type PaidPlan } from "./api";

type Paid = { razorpay_payment_id: string; razorpay_signature: string };
declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => { open: () => void };
  }
}

/** Razorpay's payment window. Loaded only when someone is about to pay. */
function loadCheckout(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve();
    s.onerror = () => { s.remove(); reject(new Error("The payment window didn’t load. Check your connection and try again.")); };
    document.head.append(s);
  });
}

/** Opens Razorpay. "closed" means the person left without paying; an error after paying says so. */
export async function pay(plan: PaidPlan): Promise<Billing | "closed" | "paid"> {
  const [order] = await Promise.all([startCheckout(plan), loadCheckout()]);
  return new Promise((resolve) => {
    new window.Razorpay!({
      key: order.key_id, subscription_id: order.subscription_id, name: "Jarvis", description: `${order.name} plan, monthly`, theme: { color: "#2038d6" },
      // Paid but not confirmed yet is still paid: the caller keeps checking.
      handler: (p: Paid) => confirmPayment(order.subscription_id, p.razorpay_payment_id, p.razorpay_signature).then(resolve, () => resolve("paid")),
      modal: { ondismiss: () => resolve("closed") },
    }).open();
  });
}
