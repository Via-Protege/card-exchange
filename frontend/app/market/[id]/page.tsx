"use client";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Alert } from "@/components/Alert";
import { Chart } from "@/components/Chart";
import { api, money, toCents } from "@/lib/api";

export default function MarketDetail() {
  const { id } = useParams<{ id: string }>();
  const [m, setM] = useState<any>(null);
  const [myItems, setMyItems] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ error?: string; ok?: string }>({});
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [price, setPrice] = useState("");
  const [item, setItem] = useState("");
  const [kind, setKind] = useState("buy_below");
  const [trig, setTrig] = useState({ trigger: "", limit: "", item: "" });

  const load = useCallback(async () => {
    try {
      setM(await api(`/market/classes/${id}`));
      const mine = await api("/cards/mine");
      setMyItems(mine.items.filter((i: any) => i.class_id === id && i.status === "in_vault"));
    } catch (e) { setMsg({ error: (e as Error).message }); }
  }, [id]);
  useEffect(() => {
    load();
    const t = setInterval(load, 5000); // live-ish refresh
    return () => clearInterval(t);
  }, [load]);

  async function submit(path: string, json: unknown, ok: string) {
    setMsg({});
    try { const r = await api(path, { method: "POST", json }); setMsg({ ok: typeof ok === "string" ? ok.replace("{status}", r.status) : ok }); load(); }
    catch (e) { setMsg({ error: (e as Error).message }); }
  }

  async function cancel(orderId: string) {
    try { await api(`/market/orders/${orderId}`, { method: "DELETE" }); load(); } catch (e) { setMsg({ error: (e as Error).message }); }
  }

  if (!m) return <Alert error={msg.error} />;
  const s = m.summary;
  const fee = side === "sell" && price ? Math.floor((toCents(price) * 300 + 5000) / 10000) : 0; // same rounding as the backend
  return (
    <>
      <h1>{m.card.name} <span className="estimate">{m.grade_label}</span></h1>
      <p className="muted">{[m.card.year, m.card.set_name, m.card.number, m.card.variant].filter(Boolean).join(" · ")}</p>
      <div className="card stats">
        <div><span>Last</span><p className="stat">{money(s.last_cents)}</p></div>
        <div><span>24h</span><p className={`stat ${s.change_24h_pct == null ? "" : s.change_24h_pct >= 0 ? "up" : "down"}`}>{s.change_24h_pct == null ? "—" : `${s.change_24h_pct}%`}</p></div>
        <div><span>Best bid</span><p className="stat">{money(s.bid_cents)}</p></div>
        <div><span>Best ask</span><p className="stat">{money(s.ask_cents)}</p></div>
        <div><span>Reference</span><p className="stat">{money(m.reference.price_cents)}</p><span style={{ textTransform: "none" }}>{m.reference.note}</span></div>
      </div>
      <div className="card"><h2>Price history</h2><Chart points={m.history} /></div>
      <Alert error={msg.error} ok={msg.ok} />
      <div className="grid2">
        <form className="card" onSubmit={(e) => { e.preventDefault(); submit("/market/orders", { class_id: id, side, price_cents: toCents(price), item_id: side === "sell" ? item : null }, "Order placed: {status}."); }}>
          <h2>Place an order</h2>
          <div className="row">
            <div><label htmlFor="side">Side</label><select id="side" value={side} onChange={(e) => setSide(e.target.value as "buy" | "sell")}><option value="buy">Buy</option><option value="sell">Sell</option></select></div>
            <div><label htmlFor="price">Limit price ($)</label><input id="price" inputMode="decimal" required value={price} onChange={(e) => setPrice(e.target.value)} /></div>
          </div>
          {side === "sell" && (
            <div><label htmlFor="item">Your card</label>
              <select id="item" required value={item} onChange={(e) => setItem(e.target.value)}>
                <option value="">Choose…</option>{myItems.map((i) => <option key={i.id} value={i.id}>{i.card.name}, {i.grade_label}</option>)}
              </select>
              {myItems.length === 0 && <p className="muted">You have no cards in this market in the vault.</p>}
              {price && <p className="muted">3% seller fee {money(fee)}. You receive {money(toCents(price) - fee)}.</p>}
            </div>)}
          {side === "buy" && <p className="muted">Your card is authorized for the full limit price; you&apos;re only charged the fill price.</p>}
          <button className="btn gold">{side === "buy" ? "Place buy order" : "List for sale"}</button>
        </form>
        <form className="card" onSubmit={(e) => { e.preventDefault(); submit("/market/triggers", { class_id: id, kind, trigger_cents: toCents(trig.trigger), limit_cents: toCents(trig.limit), item_id: kind === "buy_below" ? null : trig.item }, "Trigger armed."); }}>
          <h2>Price trigger</h2>
          <label htmlFor="kind">When</label>
          <select id="kind" value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="buy_below">Auto-buy when the price falls to…</option>
            <option value="sell_above">Sell when the price rises to… (take profit)</option>
            <option value="sell_below">Sell when the price falls to… (stop-loss)</option>
          </select>
          <div className="row">
            <div><label htmlFor="trigger">Trigger price ($)</label><input id="trigger" inputMode="decimal" required value={trig.trigger} onChange={(e) => setTrig({ ...trig, trigger: e.target.value })} /></div>
            <div><label htmlFor="limit">{kind === "buy_below" ? "Pay at most ($)" : "Sell for at least ($)"}</label><input id="limit" inputMode="decimal" required value={trig.limit} onChange={(e) => setTrig({ ...trig, limit: e.target.value })} /></div>
          </div>
          {kind !== "buy_below" && (
            <select aria-label="Card for this trigger" required value={trig.item} onChange={(e) => setTrig({ ...trig, item: e.target.value })}>
              <option value="">Choose your card…</option>{myItems.map((i) => <option key={i.id} value={i.id}>{i.card.name}, {i.grade_label}</option>)}
            </select>)}
          <p className="muted">Triggers fire on this exchange&apos;s trade price only and last up to 7 days.{kind === "buy_below" && " Your card is authorized for the maximum now."}</p>
          <button className="btn">Arm trigger</button>
        </form>
      </div>
      <div className="grid2">
        <div className="card"><h2>Order book</h2>
          <table><thead><tr><th>Bids</th><th>#</th><th>Asks</th><th>#</th></tr></thead><tbody>
            {Array.from({ length: Math.max(m.book.bids.length, m.book.asks.length, 1) }).map((_, i) => (
              <tr key={i}><td className="up">{money(m.book.bids[i]?.price_cents)}</td><td>{m.book.bids[i]?.count ?? ""}</td>
                <td className="down">{money(m.book.asks[i]?.price_cents)}</td><td>{m.book.asks[i]?.count ?? ""}</td></tr>))}
          </tbody></table>
        </div>
        <div className="card"><h2>My open orders</h2>
          {m.my_orders.length === 0 ? <p className="muted">None.</p> : (
            <table><tbody>{m.my_orders.map((o: any) => (
              <tr key={o.id}><td>{o.side === "buy" ? "Buy" : "Sell"} at {money(o.price_cents)}</td><td><button className="btn small ghost" onClick={() => cancel(o.id)}>Cancel</button></td></tr>))}
            </tbody></table>)}
        </div>
      </div>
    </>
  );
}
