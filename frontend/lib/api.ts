export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function detail(body: unknown, status: number): string {
  const d = (body as { detail?: unknown })?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => (e as { msg?: string }).msg ?? "Invalid input").join("; ");
  return status >= 500 ? "Something went wrong. Please try again." : `Request failed (${status})`;
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const res = await fetch(`/api${path}`, {
    credentials: "include",
    ...rest,
    headers: json !== undefined ? { "Content-Type": "application/json", ...(rest.headers || {}) } : rest.headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, detail(body, res.status));
  return body as T;
}

export const money = (cents: number | null | undefined) =>
  cents == null ? "—" : (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });

export const toCents = (dollars: string) => Math.round(parseFloat(dollars) * 100);

export type User = { id: string; email: string; is_admin: boolean; has_payment_method: boolean; seller_account: boolean };

export const STATUS_LABEL: Record<string, string> = {
  not_in_vault: "Not in vault", in_transit: "In transit", pending_review: "Being checked",
  awaiting_seller: "Your decision needed", in_vault: "In vault", shipping_out: "Shipping out",
  shipped: "Shipped", returned: "Returned",
};
