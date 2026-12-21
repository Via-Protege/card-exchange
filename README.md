# Card Exchange

A trading-card exchange from **Via Protego LLC** for sports cards and Pokémon, built to trade like a cryptocurrency exchange: live prices, order books, buy/sell limits, high/low price triggers and automatic purchases. It's backed by a physical vault and graded by **Dorothy**, Via Protego's AI.

> **Status: in development.** Phase 1 (Dorothy's grading service) is complete. The exchange app itself (phases 2–4) hasn't been built yet. The first release will be a **demo beta**: Stripe test mode, no real money.

## How it works

1. **Scan.** Photograph the front and back of a card. Dorothy identifies it and estimates its grade on both the **PSA** and **SGC** scales, with centering, corners, edges and surface scores and plain-language reasons.
2. **Vault.** Cards are mailed to the Via Protego vault. At check-in, Dorothy compares the card to the seller's photos, flags possible counterfeits or alterations for a person to review, and sets the final grade. Slabbed PSA and SGC cards are verified against their certification records.
3. **Trade.** Vaulted cards trade instantly. Each card, grading company and grade has its own order book and live price chart. Ownership changes hands; the card stays safe in the vault.
4. **Ship out.** Owners can ask for a card to be shipped to them at any time.

**Grades are estimates.** A Dorothy grade is shown as "Dorothy estimate, PSA scale" (or SGC). It is never an official PSA or SGC grade.

## Architecture

```
Browser / phone ──> card-exchange frontend (Next.js)
                        │
                        ▼
                 card-exchange backend (FastAPI)
                  │        │        │          │
   Dorothy grading API   Stripe   Price data  PSA/SGC cert
  (dorothy-guardian-core) Connect  sources     lookups
```

- **This repo:** the exchange: accounts, catalog, listings, order matching, the ownership ledger, vault operations and Stripe Connect.
- **[dorothy-guardian-core](https://github.com/Via-Protego/dorothy-guardian-core):** the grading service (`/grading/predict`, `/grading/verify-intake`, `/grading/verify-slab`). See its [`docs/grading-service.md`](https://github.com/Via-Protego/dorothy-guardian-core/blob/main/docs/grading-service.md).
- **Stack:** Python FastAPI, SQLAlchemy and PostgreSQL; Next.js and React; Docker Compose. AI runs through OpenRouter (`openai/gpt-6-luna`).
- **Payments:** Stripe Connect. Buyer funds stay with Stripe and are never held by Via Protego. Each buy order is backed by a card authorization capped at the order's maximum price, so auto-buy can never spend more than the buyer approved. Sellers pay a 3% fee; buyers pay the listed price.

## Roadmap

| Phase | What | Status |
|---|---|---|
| 1 | **Dorothy grading service:** PSA/SGC estimates, vault intake checks, slab checks, accuracy benchmark | ✅ Done ([dorothy-guardian-core #17](https://github.com/Via-Protego/dorothy-guardian-core/pull/17)) |
| 2 | **Exchange basics:** accounts, scanning, card catalog, portfolio, live price charts | Next |
| 3 | **Trading with Stripe:** order books, limits, price triggers, auto-buy, seller payouts (test mode) | Planned |
| 4 | **Vault operations:** mail-in, check-in, certification checks, accept-or-return, ship-out | Planned |

Before Dorothy's grades are relied on for trading, her accuracy is measured against cards with known PSA and SGC grades (see `backend/benchmarks/` in dorothy-guardian-core).

## Demo beta

- **Test money only:** Stripe test mode, no real charges or payouts.
- **The owner's cards only:** only Via Protego's own cards are in the vault. Testers buy and trade them with test money.
- **No mail-in or ship-out:** demo ownership never becomes a claim on a physical card.
- **Admin reset:** returns every card to the owner between test rounds.

**Going live** means turning on live Stripe keys, mail-in and ship-out. That needs vault insurance, a mailing address, Stripe's live review, and terms of service covering custody and estimated grades.

## Documents

- [Design](docs/superpowers/specs/2026-12-21-card-exchange-design.md): the why, goals, decisions and full system design.
- [Phase 1 plan](docs/superpowers/plans/2026-12-21-phase1-dorothy-grading-service.md): how the grading service was built.

## Development

There's no application code in this repo yet; phase 2 adds the backend and frontend. To work on grading, see [dorothy-guardian-core](https://github.com/Via-Protego/dorothy-guardian-core).

---

Via Protego LLC · The Way of Protection.
