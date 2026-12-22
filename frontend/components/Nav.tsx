"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useUser } from "@/lib/useUser";

export function Nav() {
  const { user } = useUser();
  const router = useRouter();
  return (
    <header className="nav">
      <div className="wrap nav-inner">
        <Link href="/" className="brand">Storm Cellar Security <span>Card Exchange</span></Link>
        <nav>
          {user && (
            <>
              <Link href="/market">Market</Link>
              <Link href="/scan">Scan</Link>
              <Link href="/portfolio">Portfolio</Link>
              <Link href="/orders">Orders</Link>
              <Link href="/account">Account</Link>
              {user.is_admin && <Link href="/admin/vault">Vault</Link>}
              <button className="linklike" onClick={async () => { await api("/auth/logout", { method: "POST" }); router.push("/login"); router.refresh(); }}>Log out</button>
            </>
          )}
          {user === null && (<><Link href="/login">Log in</Link><Link href="/signup" className="btn small">Sign up</Link></>)}
        </nav>
      </div>
    </header>
  );
}
