type Pred = {
  status: string; photo_guidance?: string | null; flags?: Record<string, boolean>;
  card?: { name: string; set_name?: string | null; year?: number | null; number?: string | null; variant?: string | null } | null;
  psa?: { grade: number; confidence: number; reasons: string[] } | null;
  sgc?: { grade: number; label?: string | null; confidence: number; reasons: string[] } | null;
};

const FLAG_TEXT: Record<string, string> = {
  possible_counterfeit: "Possible counterfeit", possible_reprint: "Possible reprint", trimming: "Possible trimming",
  recoloring: "Possible recoloring",
};

export function Prediction({ p }: { p: Pred }) {
  if (p.status === "retake_photos") return <p className="alert error">Dorothy can&apos;t judge these photos. {p.photo_guidance}</p>;
  if (p.status !== "ok") return <p className="alert error">Dorothy couldn&apos;t grade this card. A person will need to look at it.</p>;
  const flags = Object.entries(p.flags || {}).filter(([k, v]) => v && FLAG_TEXT[k]).map(([k]) => FLAG_TEXT[k]);
  return (
    <div>
      <div className="grid2">
        <div className="card">
          <span className="estimate">Dorothy estimate · PSA scale</span>
          <p className="stat">{p.psa!.grade}</p>
          <p className="muted">Confidence {Math.round(p.psa!.confidence * 100)}%</p>
          <ul className="reasons">{p.psa!.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        </div>
        <div className="card">
          <span className="estimate">Dorothy estimate · SGC scale</span>
          <p className="stat">{p.sgc!.grade}{p.sgc!.label ? ` ${p.sgc!.label === "PRISTINE" ? "Pristine" : "Gem Mint"}` : ""}</p>
          <p className="muted">Confidence {Math.round(p.sgc!.confidence * 100)}%</p>
          <ul className="reasons">{p.sgc!.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        </div>
      </div>
      {flags.length > 0 && <p className="flags">Flagged for review: {flags.join(", ")}</p>}
      <p className="muted">These are Dorothy&apos;s estimates, not official PSA or SGC grades.</p>
    </div>
  );
}
