"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Alert } from "@/components/Alert";
import { Prediction } from "@/components/Prediction";
import { api } from "@/lib/api";

export default function Scan() {
  const router = useRouter();
  const [scan, setScan] = useState<{ scan_id: string; prediction: any } | null>(null);
  const [ident, setIdent] = useState({ name: "", set_name: "", year: "", number: "", variant: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true); setError(null); setScan(null);
    try {
      const r = await api("/cards/scan", { method: "POST", body: new FormData(e.currentTarget) });
      setScan(r);
      const c = r.prediction.card || {};
      setIdent({ name: c.name || "", set_name: c.set_name || "", year: c.year ? String(c.year) : "", number: c.number || "", variant: c.variant || "" });
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }

  async function add() {
    setBusy(true); setError(null);
    try {
      await api("/cards", { method: "POST", json: { scan_id: scan!.scan_id, ...ident, year: ident.year ? Number(ident.year) : null } });
      router.push("/portfolio");
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <>
      <h1>Scan a card</h1>
      <form className="card" onSubmit={upload}>
        <div className="row">
          <div><label htmlFor="front">Front photo</label><input id="front" name="front" type="file" accept="image/jpeg,image/png" capture="environment" required /></div>
          <div><label htmlFor="back">Back photo</label><input id="back" name="back" type="file" accept="image/jpeg,image/png" capture="environment" required /></div>
        </div>
        <div className="row">
          <div><label htmlFor="category">Category</label>
            <select id="category" name="category" defaultValue="pokemon"><option value="pokemon">Pokémon</option><option value="sports">Sports</option></select></div>
          <div><label htmlFor="hint">What is it? (optional)</label><input id="hint" name="hint" maxLength={200} placeholder="e.g. 1999 Base Set Charizard" /></div>
        </div>
        <p className="muted">Tips: lay the card flat in even light, fill the frame, no sleeve or glare.</p>
        <button className="btn" disabled={busy}>{busy && !scan ? "Dorothy is looking…" : "Grade with Dorothy"}</button>
      </form>
      <Alert error={error} />
      {scan && (
        <section className="card">
          <h2>Dorothy&apos;s estimate</h2>
          <Prediction p={scan.prediction} />
          {scan.prediction.status === "ok" && (
            <>
              <h3>Confirm the card</h3>
              <div className="row">
                {(["name", "set_name", "year", "number", "variant"] as const).map((k) => (
                  <div key={k}><label htmlFor={k}>{{ name: "Name", set_name: "Set", year: "Year", number: "Number", variant: "Variant" }[k]}</label>
                    <input id={k} value={ident[k]} onChange={(e) => setIdent({ ...ident, [k]: e.target.value })} required={k === "name"} /></div>
                ))}
              </div>
              <p><button className="btn gold" onClick={add} disabled={busy || !ident.name}>Add to my portfolio</button></p>
            </>
          )}
        </section>
      )}
    </>
  );
}
