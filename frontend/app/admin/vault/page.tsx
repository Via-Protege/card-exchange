"use client";
import { useCallback, useEffect, useState } from "react";
import { Alert } from "@/components/Alert";
import { api, money, STATUS_LABEL } from "@/lib/api";

function Result({ r }: { r: any }) {
  if (!r) return null;
  if (r.status !== "ok") return <p className="flags">Dorothy: {r.status.replaceAll("_", " ")}. {r.photo_guidance}</p>;
  if (r.kind === "slab") return (
    <div><strong>Slab check: {r.verdict}</strong>{r.tamper_signs?.length > 0 && <ul className="reasons flags">{r.tamper_signs.map((t: string) => <li key={t}>{t}</li>)}</ul>}</div>);
  const flags = Object.entries(r.flags || {}).filter(([, v]) => v).map(([k]) => k.replaceAll("_", " "));
  return (
    <div>
      <strong>Same card: {r.same_card}</strong> · Vault estimate PSA scale {r.psa?.grade}, SGC scale {r.sgc?.grade}
      <ul className="reasons">{[...(r.match_reasons || []), ...(r.condition_changes || [])].map((t: string) => <li key={t}>{t}</li>)}</ul>
      {flags.length > 0 && <p className="flags">Flags: {flags.join(", ")}</p>}
    </div>);
}

export default function VaultAdmin() {
  const [queue, setQueue] = useState<any[]>([]);
  const [payouts, setPayouts] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ error?: string; ok?: string }>({});
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => Promise.all([api("/admin/vault/queue"), api("/admin/payouts")])
    .then(([q, p]) => { setQueue(q); setPayouts(p); }).catch((e) => setMsg({ error: e.message })), []);

  async function retry(id: string) {
    try { await api(`/admin/payouts/${id}/retry`, { method: "POST" }); setMsg({ ok: "Seller paid." }); load(); }
    catch (e) { setMsg({ error: (e as Error).message }); }
  }
  useEffect(() => { load(); }, [load]);

  async function checkin(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true); setMsg({});
    const form = e.currentTarget;
    const fd = new FormData(form);
    for (const k of ["cert_company", "cert_number", "cert_grade", "cert_label"]) if (!fd.get(k)) fd.delete(k);
    try { await api("/admin/vault/checkin", { method: "POST", body: fd }); setMsg({ ok: "Checked in. Review Dorothy's result below." }); form.reset(); load(); }
    catch (err) { setMsg({ error: (err as Error).message }); } finally { setBusy(false); }
  }

  async function decide(id: string, decision: string) {
    const note = decision === "approve" ? "" : prompt("Note for the record (optional)") ?? "";
    try { await api(`/admin/vault/${id}/decision`, { method: "POST", json: { decision, note } }); load(); }
    catch (e) { setMsg({ error: (e as Error).message }); }
  }

  async function reset() {
    if (!confirm("Reset the demo? This clears every order, trigger and trade and returns all cards to their original owners.")) return;
    try { const r = await api("/admin/reset", { method: "POST" }); setMsg({ ok: `Demo reset. ${r.cards_returned} cards returned.` }); load(); }
    catch (e) { setMsg({ error: (e as Error).message }); }
  }

  return (
    <>
      <h1>Vault</h1>
      <Alert error={msg.error} ok={msg.ok} />
      <form className="card" onSubmit={checkin}>
        <h2>Check in a card</h2>
        <div className="row">
          <div><label htmlFor="intake_code">Intake code</label><input id="intake_code" name="intake_code" required placeholder="VP-XXXXXX" /></div>
          <div><label htmlFor="vf">Front (light box)</label><input id="vf" name="front" type="file" accept="image/jpeg,image/png" required /></div>
          <div><label htmlFor="vb">Back (light box)</label><input id="vb" name="back" type="file" accept="image/jpeg,image/png" required /></div>
        </div>
        <details><summary>It&apos;s a PSA or SGC slab</summary>
          <div className="row">
            <div><label htmlFor="cc">Company</label><select id="cc" name="cert_company" defaultValue=""><option value="">—</option><option>PSA</option><option>SGC</option></select></div>
            <div><label htmlFor="cn">Cert number</label><input id="cn" name="cert_number" /></div>
            <div><label htmlFor="cg">Grade on label</label><input id="cg" name="cert_grade" inputMode="decimal" /></div>
            <div><label htmlFor="cl">Label text</label><input id="cl" name="cert_label" placeholder="e.g. GEM MT 10" /></div>
          </div>
          <p className="muted">Look the cert number up on PSA&apos;s or SGC&apos;s site and type what the record says.</p>
        </details>
        <p><button className="btn" disabled={busy}>{busy ? "Dorothy is checking…" : "Check in"}</button></p>
      </form>
      <div className="card table-wrap"><h2>Queue</h2>
        {queue.length === 0 ? <p className="muted">Nothing waiting.</p> : (
          <table><thead><tr><th>Card</th><th>Status</th><th>Dorothy</th><th></th></tr></thead><tbody>
            {queue.map((i) => (
              <tr key={i.id}>
                <td><strong>{i.card.name}</strong><br /><span className="muted">{i.intake_code} · predicted {i.prediction?.psa?.grade ?? "—"}</span></td>
                <td><span className={`pill ${i.status}`}>{STATUS_LABEL[i.status]}</span></td>
                <td><Result r={i.intake_result} /></td>
                <td>{i.status === "pending_review" && (<>
                  <button className="btn small gold" onClick={() => decide(i.id, "approve")}>Approve</button>{" "}
                  <button className="btn small ghost" onClick={() => decide(i.id, "flag")}>Flag</button>{" "}
                  <button className="btn small ghost" onClick={() => decide(i.id, "reject")}>Reject</button></>)}</td>
              </tr>))}
          </tbody></table>)}
      </div>
      {payouts.length > 0 && (
        <div className="card table-wrap"><h2>Seller payouts that failed</h2>
          <p className="muted">The buyer paid but Stripe didn&apos;t send the seller their share. Retry once the seller&apos;s Stripe account is fixed.</p>
          <table><thead><tr><th>When</th><th>Owed</th><th></th></tr></thead><tbody>
            {payouts.map((p) => (<tr key={p.trade_id}><td>{new Date(p.at).toLocaleString()}</td><td>{money(p.amount_cents)}</td>
              <td><button className="btn small" onClick={() => retry(p.trade_id)}>Retry payout</button></td></tr>))}
          </tbody></table>
        </div>)}
      <div className="card"><h2>Demo beta</h2><p className="muted">Between test rounds, return every card to its original owner and clear the market.</p>
        <button className="btn ghost" onClick={reset}>Reset demo</button></div>
    </>
  );
}
