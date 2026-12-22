import Link from "next/link";

export default function Home() {
  return (
    <>
      <section className="hero">
        <h1>Trade cards like an exchange.</h1>
        <p>
          Sports cards and Pokémon, kept safe in the Storm Cellar Security vault and graded by Dorothy on the PSA and SGC scales.
          Live prices, buy and sell limits, price triggers and auto-buy. Trades settle instantly because the card
          never leaves the vault.
        </p>
        <p><Link className="btn gold" href="/signup">Join the demo beta</Link> <Link className="btn ghost" style={{ color: "#f5f2ea", borderColor: "#f5f2ea" }} href="/login">Log in</Link></p>
      </section>
      <div className="grid2" style={{ marginTop: "1.5rem" }}>
        <div className="card"><h3>1. Scan</h3><p>Photograph the front and back. Dorothy identifies the card and estimates its grade on the PSA and SGC scales, with reasons.</p></div>
        <div className="card"><h3>2. Vault</h3><p>At check-in, Dorothy and a person verify the card and lock in its grade. Slabs are checked against their certification record.</p></div>
        <div className="card"><h3>3. Trade</h3><p>Every card and grade has its own order book and price chart. Set limits, stop-losses and auto-buys.</p></div>
      </div>
      <p className="muted">Dorothy grades are estimates, never official PSA or SGC grades. The seller fee is 3%; buyers pay the listed price.</p>
    </>
  );
}
