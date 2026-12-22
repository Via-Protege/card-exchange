"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Alert } from "@/components/Alert";
import { api, money, STATUS_LABEL, toCents } from "@/lib/api";
import { useUser } from "@/lib/useUser";

export default function Portfolio() {
  const { user } = useUser();
  const [data, setData] = useState<{ items: any[]; totals: any } | null>(null);
  const [msg, setMsg] = useState<{ error?: string; ok?: string }>({});
  const load = useCallback(() => api("/cards/mine").then(setData).catch((e) => setMsg({ error: e.message })), []);
  useEffect(() => { load(); }, [load]);

  async function act(path: string, ok: string, method: "POST" | "PATCH" = "POST", json: unknown = {}) {
    setMsg({});
    try { await api(path, { method, json }); setMsg({ ok }); load(); }
    catch (e) { setMsg({ error: (e as Error).message }); }
  }

  if (!data) return <><h1>Portfolio</h1><Alert error={msg.error} /></>;
  const gain = data.items.reduce((s, i) => s + (i.gain_cents ?? 0), 0);
  return (
    <>
      <h1>Portfolio</h1>
      <div className="card stats">
        <div><span>Cards</span><p className="stat">{data.totals.count}</p></div>
        <div><span>Market value</span><p className="stat">{money(data.totals.value_cents)}</p></div>
        <div><span>Cost basis</span><p className="stat">{money(data.totals.cost_basis_cents)}</p></div>
        <div><span>Gain / loss</span><p className={`stat ${gain >= 0 ? "up" : "down"}`}>{money(gain)}</p></div>
      </div>
      <Alert error={msg.error} ok={msg.ok} />
      {data.items.length === 0 ? <p>No cards yet. <Link href="/scan">Scan your first card</Link>.</p> : (
        <div className="card table-wrap">
          <table>
            <thead><tr><th>Card</th><th>Grade</th><th>Status</th><th>Value</th><th>Paid</th><th></th></tr></thead>
            <tbody>
              {data.items.map((i) => (
                <tr key={i.id}>
                  <td><strong>{i.card.name}</strong><br /><span className="muted">{[i.card.year, i.card.set_name, i.card.number].filter(Boolean).join(" · ")}</span></td>
                  <td><span className="estimate">{i.grade_label}</span>{i.cert_number && <><br /><span className="muted">Cert {i.cert_number}</span></>}</td>
                  <td><span className={`pill ${i.status}`}>{STATUS_LABEL[i.status] ?? i.status}</span>
                    {i.intake_code && i.status === "in_transit" && <><br /><span className="muted">Intake code {i.intake_code}</span></>}</td>
                  <td>{money(i.value_cents)}{i.gain_cents != null && <><br /><span className={i.gain_cents >= 0 ? "up" : "down"}>{money(i.gain_cents)}</span></>}</td>
                  <td><input aria-label={`What you paid for ${i.card.name}`} defaultValue={i.cost_basis_cents != null ? (i.cost_basis_cents / 100).toFixed(2) : ""} placeholder="$"
                    style={{ maxWidth: 110 }} onBlur={(e) => e.target.value !== "" && act(`/cards/${i.id}`, "Saved.", "PATCH", { cost_basis_cents: toCents(e.target.value) })} /></td>
                  <td>
                    {i.status === "not_in_vault" && user?.is_admin && <button className="btn small" onClick={() => act("/vault/intake", "Mail-in requested. Use the intake code on the package.", "POST", { item_id: i.id })}>Send to vault</button>}
                    {i.status === "not_in_vault" && !user?.is_admin && <span className="muted">Mail-in opens at launch</span>}
                    {i.status === "awaiting_seller" && (<>
                      <p className="muted">Vault check: Dorothy estimate · PSA scale {i.grade}. Decide by {new Date(i.decision_due).toLocaleDateString()}.</p>
                      <button className="btn small" onClick={() => act(`/vault/${i.id}/accept`, "Accepted. Your card is in the vault.")}>Accept grade</button>{" "}
                      <button className="btn small ghost" onClick={() => act(`/vault/${i.id}/return`, "Return requested.")}>Return it</button></>)}
                    {i.status === "in_vault" && i.class_id && <Link className="btn small" href={`/market/${i.class_id}`}>Sell</Link>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
