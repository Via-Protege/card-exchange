export function Alert({ error, ok }: { error?: string | null; ok?: string | null }) {
  if (error) return <p className="alert error" role="alert">{error}</p>;
  if (ok) return <p className="alert ok" role="status">{ok}</p>;
  return null;
}
