# Card Exchange

A trading-card exchange from **Storm Cellar Security** for sports cards and Pokémon, built to trade like a cryptocurrency exchange: live prices, order books, buy/sell limits, high/low price triggers and automatic purchases. It's backed by a physical vault and graded by **Dorothy**, Storm Cellar Security's AI.

> **Status: demo beta ready to run.** All four phases are built: Dorothy's grading service, and the exchange's scanning, portfolio, market, trading and vault. It runs in **demo mode**: Stripe test mode (or a built-in fake), with no real money. It hasn't been deployed or tested against live Stripe yet.

## How it works

1. **Scan.** Photograph the front and back of a card. Dorothy identifies it and estimates its grade on both the **PSA** and **SGC** scales, with centering, corners, edges and surface scores and plain-language reasons.
2. **Vault.** Cards are mailed to the Storm Cellar Security vault. At check-in, Dorothy compares the card to the seller's photos, flags possible counterfeits or alterations for a person to review, and sets the final grade. Slabbed PSA and SGC cards are verified against their certification records.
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
- **[dorothy-guardian-core](https://github.com/Storm-Cellar-Security/dorothy-guardian-core):** the grading service (`/grading/predict`, `/grading/verify-intake`, `/grading/verify-slab`). See its [`docs/grading-service.md`](https://github.com/Storm-Cellar-Security/dorothy-guardian-core/blob/main/docs/grading-service.md).
- **Stack:** Python FastAPI, SQLAlchemy and PostgreSQL; Next.js and React; Docker Compose. AI runs through OpenRouter (`openai/gpt-6-luna`).
- **Payments:** Stripe Connect. Buyer funds stay with Stripe and are never held by Storm Cellar Security. Each buy order is backed by a card authorization capped at the order's maximum price, so auto-buy can never spend more than the buyer approved. Sellers pay a 3% fee; buyers pay the listed price.

## Roadmap

| Phase | What | Status |
|---|---|---|
| 1 | **Dorothy grading service:** PSA/SGC estimates, vault intake checks, slab checks, accuracy benchmark | ✅ Done ([dorothy-guardian-core #17](https://github.com/Storm-Cellar-Security/dorothy-guardian-core/pull/17)) |
| 2 | **Exchange basics:** accounts, scanning, card catalog, portfolio, live price charts | ✅ Built |
| 3 | **Trading with Stripe:** order books, limits, price triggers, auto-buy, seller payouts (test mode) | ✅ Built |
| 4 | **Vault operations:** mail-in, check-in, certification checks, accept-or-return, ship-out | ✅ Built |

Before Dorothy's grades are relied on for trading, her accuracy is measured against cards with known PSA and SGC grades (see `backend/benchmarks/` in dorothy-guardian-core).

## Demo beta

- **Test money only:** Stripe test mode, no real charges or payouts.
- **The owner's cards only:** only Storm Cellar Security's own cards are in the vault. Testers buy and trade them with test money.
- **No mail-in or ship-out:** demo ownership never becomes a claim on a physical card.
- **Admin reset:** returns every card to the owner between test rounds.

**Going live** means turning on live Stripe keys, mail-in and ship-out. That needs vault insurance, a mailing address, Stripe's live review, and terms of service covering custody and estimated grades.

## Documents

- [Design](docs/superpowers/specs/2026-12-21-card-exchange-design.md): the why, goals, decisions and full system design.
- [Phase 1 plan](docs/superpowers/plans/2026-12-21-phase1-dorothy-grading-service.md): how the grading service was built.

## Run the demo beta

### Quick start (no Dorothy, no Stripe)

The backend falls back to a clearly labelled sample grade when `DOROTHY_URL` is empty, and to a built-in fake payment gateway when `STRIPE_SECRET_KEY` is empty.

```bash
# Backend (port 8001)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env              # then set DOROTHY_URL= (empty) for the sample grader
.venv/bin/python -m app.seed you@stormcellarsecurity.com 'a-long-password' tester@example.com
.venv/bin/uvicorn app.main:app --port 8001

# Frontend (port 3000), in a second terminal
cd frontend
npm install
BACKEND_URL=http://localhost:8001 npm run dev
```

Open http://localhost:3000 and log in as the admin you seeded.

### With Dorothy and Stripe test mode

1. **Dorothy:** in `dorothy-guardian-core/backend/.env`, set an OpenRouter key and `GRADING_SERVICE_KEY`. Run Dorothy on port 8000. In this repo's `backend/.env`, set `DOROTHY_URL=http://localhost:8000` and set `DOROTHY_SERVICE_KEY` to the same key.
2. **Stripe:**
   - In the Stripe dashboard (test mode), enable Connect.
   - Copy the test secret and publishable keys into `STRIPE_SECRET_KEY` and `STRIPE_PUBLISHABLE_KEY`.
   - Point a webhook at `/payments/webhook` (for example with `stripe listen --forward-to localhost:8001/payments/webhook`) and set `STRIPE_WEBHOOK_SECRET`.
   - Testers use Stripe's test card numbers.
3. **Or run everything with Docker:** with both repos side by side, run `docker compose up --build`. That starts Postgres, Dorothy, the backend and the frontend.

### A demo round

1. **Admin:** scan your cards, choose **Send to vault**, then check each one in on the **Vault** page (light-box photos; slab details if it's a PSA or SGC slab) and approve it.
2. **Admin:** go to **Account → Set up payouts**, then list cards from the market page.
3. **Testers:** sign up, add the demo test card under **Account**, then buy, set limits, stop-losses and auto-buys.
4. **Admin:** **Vault → Reset demo** returns every card and clears the market for the next round.

### Tests

```bash
cd backend && .venv/bin/pytest -q        # 82 tests: auth, scanning, payments, matching, triggers, vault, crash recovery
cd frontend && npx tsc --noEmit && npm run build
```

## Known limits before launch

- **Single backend worker:** the matching lock is in-process. Before running more than one worker, add a database lock.
- **Crash safety:** a fill is recorded as "filling" before any money moves. Both the capture and the seller payout use Stripe idempotency keys. At startup the backend asks Stripe about any unfinished fill, then finishes it or puts the listing back. Failed seller payouts appear under **Vault → Seller payouts that failed** with a retry button.
- **Real-money guard:** outside demo mode, or with Stripe keys set, the backend won't start until `SESSION_SECRET` is a long random value. Outside demo mode it also needs `SESSION_COOKIE_SECURE=true`.
- **Order lifetime:** orders and triggers last at most 7 days, matching card authorization expiry. Automatic re-authorization isn't built yet.
- **Certification records** are typed in by vault staff. There's no automatic PSA or SGC lookup.
- **Database setup:** tables are created on startup. Add migrations (Alembic) before real data. Until then, delete `exchange.db` whenever the models change.
- **Market pages refresh every 5–10 seconds.** A WebSocket endpoint (`/ws/market/{id}`) exists but the web app doesn't use it yet.
- **Not yet tested against live Stripe:** the Stripe integration is covered by tests against a fake Stripe client, but hasn't been run against real Stripe test keys.

---

Storm Cellar Security · A safe place when things get stormy.
