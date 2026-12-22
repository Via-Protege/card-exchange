"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert } from "@/components/Alert";
import { api } from "@/lib/api";

export default function Account() {
  const [status, setStatus] = useState<any>(null);
  const [msg, setMsg] = useState<{ error?: string; ok?: string }>({});
  const [stripeForm, setStripeForm] = useState<{ stripe: any; elements: any } | null>(null);
  const mountRef = useRef<HTMLDivElement>(null);
  const load = useCallback(() => api("/payments/status").then(setStatus).catch((e) => setMsg({ error: e.message })), []);
  useEffect(() => { load(); }, [load]);

  async function addCard() {
    setMsg({});
    try {
      const si = await api("/payments/setup-intent", { method: "POST" });
      if (si.mode === "fake") {
        await api("/payments/method", { method: "POST", json: { payment_method_id: "pm_fake_visa" } });
        setMsg({ ok: "Demo test card added. No real money is used." }); load();
        return;
      }
      const { loadStripe } = await import("@stripe/stripe-js");
      const stripe = await loadStripe(si.publishable_key);
      const elements = stripe!.elements({ clientSecret: si.client_secret });
      elements.create("payment").mount(mountRef.current!);
      setStripeForm({ stripe, elements });
    } catch (e) { setMsg({ error: (e as Error).message }); }
  }

  async function confirmCard() {
    const { stripe, elements } = stripeForm!;
    const { error, setupIntent } = await stripe.confirmSetup({ elements, redirect: "if_required" });
    if (error) { setMsg({ error: error.message }); return; }
    await api("/payments/method", { method: "POST", json: { payment_method_id: setupIntent.payment_method } });
    setStripeForm(null); setMsg({ ok: "Card saved." }); load();
  }

  async function payouts() {
    try { const r = await api("/payments/seller-onboarding", { method: "POST" }); window.location.href = r.url; }
    catch (e) { setMsg({ error: (e as Error).message }); }
  }

  return (
    <>
      <h1>Account</h1>
      <Alert error={msg.error} ok={msg.ok} />
      {status && (
        <div className="grid2">
          <div className="card"><h2>Paying for cards</h2>
            <p>{status.has_payment_method ? "A card is on file." : "Add a card to place buy orders and auto-buys."}</p>
            <p className="muted">Each buy order puts a hold on your card for its maximum price. You&apos;re only charged when it fills, and only the fill price. Storm Cellar Security never holds your money.</p>
            <div ref={mountRef} />
            {stripeForm ? <button className="btn gold" onClick={confirmCard}>Save card</button>
              : <button className="btn" onClick={addCard}>{status.has_payment_method ? "Replace card" : "Add card"}</button>}
            {status.mode === "fake" && <p className="muted">Demo mode: a test card is used and nothing is charged.</p>}
          </div>
          <div className="card"><h2>Getting paid</h2>
            <p>{status.seller_ready ? "Payouts are set up. You can sell cards in the vault." : "Set up payouts with Stripe before selling."}</p>
            <p className="muted">Sales pay the listed price minus a 3% seller fee, straight to your bank through Stripe.</p>
            {!status.seller_ready && <button className="btn" onClick={payouts}>Set up payouts</button>}
          </div>
        </div>
      )}
    </>
  );
}
