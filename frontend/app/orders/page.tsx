"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Alert } from "@/components/Alert";
import { api, money } from "@/lib/api";

const KIND: Record<string, string> = { buy_below: "Auto-buy at or below", sell_above: "Take profit at or above", sell_below: "Stop-loss at or below" };

export default function Orders() {
  const [orders, setOrders] = useState<any[]>([]);
  const [triggers, setTriggers] = useState<any[]>([]);
  const [trades, setTrades] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const [o, t, tr] = await Promise.all([api("/market/orders/mine"), api("/market/triggers/mine"), api("/market/trades/mine")]);
      setOrders(o); setTriggers(t); setTrades(tr);
    } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function del(path: string) {
    try { await api(path, { method: "DELETE" }); load(); } catch (e) { setError((e as Error).message); }
  }

  return (
    <>
      <h1>Orders</h1>
      <Alert error={error} />
      <div className="card table-wrap"><h2>Orders</h2>
        {orders.length === 0 ? <p className="muted">No orders yet. Browse the <Link href="/market">market</Link>.</p> : (
          <table><thead><tr><th>Side</th><th>Price</th><th>Status</th><th>Expires</th><th></th></tr></thead><tbody>
            {orders.map((o) => (
              <tr key={o.id}><td><Link href={`/market/${o.class_id}`}>{o.side === "buy" ? "Buy" : "Sell"}</Link>{o.trigger_id && <span className="muted"> (trigger)</span>}</td>
                <td>{money(o.price_cents)}</td><td>{o.status.replace("_", " ")}</td><td>{new Date(o.expires_at).toLocaleDateString()}</td>
                <td>{o.status === "open" && <button className="btn small ghost" onClick={() => del(`/market/orders/${o.id}`)}>Cancel</button>}</td></tr>))}
          </tbody></table>)}
      </div>
      <div className="card table-wrap"><h2>Price triggers</h2>
        {triggers.length === 0 ? <p className="muted">No triggers.</p> : (
          <table><thead><tr><th>Trigger</th><th>Limit</th><th>Status</th><th></th></tr></thead><tbody>
            {triggers.map((t) => (
              <tr key={t.id}><td><Link href={`/market/${t.class_id}`}>{KIND[t.kind]} {money(t.trigger_cents)}</Link></td><td>{money(t.limit_cents)}</td><td>{t.status}</td>
                <td>{t.status === "armed" && <button className="btn small ghost" onClick={() => del(`/market/triggers/${t.id}`)}>Cancel</button>}</td></tr>))}
          </tbody></table>)}
      </div>
      <div className="card table-wrap"><h2>Trades</h2>
        {trades.length === 0 ? <p className="muted">No trades yet.</p> : (
          <table><thead><tr><th>When</th><th>Side</th><th>Price</th><th>Fee</th></tr></thead><tbody>
            {trades.map((t) => (<tr key={t.id}><td>{new Date(t.at).toLocaleString()}</td><td>{t.side === "buy" ? "Bought" : "Sold"}</td><td>{money(t.price_cents)}</td><td>{money(t.fee_cents)}</td></tr>))}
          </tbody></table>)}
      </div>
    </>
  );
}
