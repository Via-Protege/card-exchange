"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { Alert } from "./Alert";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [adult, setAdult] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api(`/auth/${mode}`, { method: "POST", json: mode === "signup" ? { email, password, confirm_adult: adult } : { email, password } });
      window.location.href = "/market";
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }

  return (
    <form className="card" style={{ maxWidth: 440 }} onSubmit={submit}>
      <h1>{mode === "signup" ? "Create your account" : "Log in"}</h1>
      <label htmlFor="email">Email</label>
      <input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <label htmlFor="password">Password</label>
      <input id="password" type="password" autoComplete={mode === "signup" ? "new-password" : "current-password"} required
        minLength={mode === "signup" ? 10 : undefined} value={password} onChange={(e) => setPassword(e.target.value)} />
      {mode === "signup" && (
        <>
          <p className="muted">At least 10 characters.</p>
          <label><input type="checkbox" checked={adult} onChange={(e) => setAdult(e.target.checked)} required /> I am 18 or older</label>
        </>
      )}
      <Alert error={error} />
      <p><button className="btn" disabled={busy}>{mode === "signup" ? "Sign up" : "Log in"}</button></p>
      <p className="muted">{mode === "signup" ? <>Have an account? <Link href="/login">Log in</Link></> : <>New here? <Link href="/signup">Sign up</Link></>}</p>
    </form>
  );
}
