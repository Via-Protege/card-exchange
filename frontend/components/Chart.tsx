export function Chart({ points }: { points: { price_cents: number; at: string }[] }) {
  if (points.length < 2) return <p className="muted">Not enough trades for a chart yet.</p>;
  const w = 640, h = 180, pad = 8;
  const ys = points.map((p) => p.price_cents);
  const min = Math.min(...ys), max = Math.max(...ys), span = max - min || 1;
  const d = points.map((p, i) => {
    const x = pad + (i / (points.length - 1)) * (w - 2 * pad);
    const y = h - pad - ((p.price_cents - min) / span) * (h - 2 * pad);
    return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  const up = ys[ys.length - 1] >= ys[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="chart" role="img"
      aria-label={`Price history: ${points.length} trades, from ${(ys[0] / 100).toFixed(2)} to ${(ys[ys.length - 1] / 100).toFixed(2)} dollars`}>
      <path d={d} fill="none" stroke={up ? "#2f8f5b" : "#b4413c"} strokeWidth="2.5" />
    </svg>
  );
}
