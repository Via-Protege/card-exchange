"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Alert } from "@/components/Alert";
import { api, money } from "@/lib/api";

export default function Market() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const load = () => api("/market/classes").then(setRows).catch((e) => setError(e.message));
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);
  return (
    <>
      <h1>Market</h1>
      <Alert error={error} />
      {rows && rows.length === 0 && <p className="muted">No cards are trading yet. Markets open when cards are checked into the vault.</p>}
      {rows && rows.length > 0 && (
        <div className="card table-wrap">
          <table>
            <thead><tr><th>Card</th><th>Grade</th><th>Last</th><th>24h</th><th>Bid</th><th>Ask</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id}>
                <td><Link href={`/market/${r.id}`}><strong>{r.card.name}</strong></Link><br /><span className="muted">{[r.card.year, r.card.set_name].filter(Boolean).join(" · ")}</span></td>
                <td><span className="estimate">{r.grade_label}</span></td>
                <td>{money(r.last_cents)}</td>
                <td className={r.change_24h_pct == null ? "muted" : r.change_24h_pct >= 0 ? "up" : "down"}>{r.change_24h_pct == null ? "—" : `${r.change_24h_pct > 0 ? "+" : ""}${r.change_24h_pct}%`}</td>
                <td>{money(r.bid_cents)}</td><td>{money(r.ask_cents)}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
