# Phases 2–4: Card Exchange Demo Beta Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** A working demo-beta exchange. People sign up, scan cards through Dorothy, track a portfolio, and see live prices. They trade vaulted cards with limit orders, price triggers and auto-buy, paid through Stripe (test mode) or a built-in fake gateway. The owner runs vault check-in, slab checks, accept-or-return and resets.

**Architecture:**
- `backend/`: FastAPI, SQLAlchemy 2 async. SQLite in development and tests; Postgres via `DATABASE_URL`.
- Each external dependency sits behind a small interface with a fake for tests and keyless demos: the Dorothy grading client, Stripe payments, and price sources.
- Matching runs in one in-process writer per tradable class (an `asyncio.Lock`). Each fill is one database transaction.
- `frontend/`: a Next.js 16 app that talks to the backend through a typed fetch wrapper.

**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy[asyncio], aiosqlite or asyncpg, passlib[bcrypt], itsdangerous, httpx, stripe, python-multipart, pytest and pytest-asyncio. Next.js 16, React 19, TypeScript, and `@stripe/stripe-js` (loaded only when a publishable key is set).

**Spec:** `docs/superpowers/specs/2026-12-21-card-exchange-design.md` (§4, §8.3–§8.7)

## Global Constraints
- **Money:**
  - Stored as integer cents.
  - Platform fee: `fee = round_half_up(price * 3 / 100)`, paid by the seller. Buyers pay the listed price.
  - Money is never held in an internal balance. Buyer funds are only Stripe authorizations and captures.
- **Grading basis:** `PSA`, `SGC` or `DOROTHY-PSA`. Raw cards trade only on `DOROTHY-PSA`. Grade values follow the PSA and SGC scales used in Dorothy's schemas.
- **Every Dorothy grade shown says "Dorothy estimate".** The exact UI copy is `Dorothy estimate · PSA scale`.
- **Only `in_vault` items can be sold.** Listing an item removes it from sale elsewhere. A ship-out request cancels its open sell orders.
- **Triggers** fire on the last **exchange** trade price only, never on reference prices.
- **A buy order or buy trigger needs a live authorization** for its full limit price before it's accepted. A fill captures only the fill price.
- **Demo mode** (`DEMO_MODE=true`, the default):
  - mail-in is limited to admins
  - ship-out is disabled
  - a banner on every page reads `Demo beta: test money, demo ownership.`
  - the admin reset is available
- **Authentication:** passwords hashed with bcrypt. Sessions use a signed, httponly cookie. Users must confirm they're 18 or older at signup. Admin routes need `is_admin`.
- **No card numbers touch the backend.** The real gateway uses Stripe SetupIntents and payment methods. The fake gateway uses `pm_fake_*` tokens.

## Rulings made while planning (spec gaps)
- **Separate charges and transfers** replace Stripe's application fee. A buy authorization is made before the seller is known, so the seller's share (price minus fee) is transferred on fill. The fee stays on the platform. This matches §8.4's money flow.
- **Order and trigger lifetime is capped at 7 days** in the beta, matching card authorization expiry. Re-authorization (§8.4) is deferred and documented.
- **Certification records are entered by staff** in the beta (a `CertLookup` interface with a manual implementation), because PSA's API needs an access key and SGC has no public API.
- **Reference prices:** a `PriceSource` interface, a Pokémon source using the public Pokémon TCG API's TCGplayer raw prices, and a null source for sports cards. Results are cached for 6 hours.

## Review Focus
1. **Two buyers race for one card:** exactly one fill. The other order stays open. The item has one owner. (Test: concurrent orders.)
2. **A capture fails at fill time:** no ownership change, the buy order is marked `payment_failed`, the sell order stays open. (Test.)
3. **A seller lists an item that isn't in the vault, or isn't theirs:** 400 or 403. (Test.)
4. **A trigger fires when the price crosses it, not only on an exact match:** for example, sell-below 1000 fires on a 900 trade. (Test.)
5. **A demo reset during open orders:** every authorization is cancelled, orders, trades and triggers are cleared, and items go back to the owner's account. (Test.)

---

### Task 1: Backend foundation: config, database, models, auth
**Files:** `backend/app/{__init__,config,db,models,security,deps,main}.py`, `backend/app/routers/auth.py`, `backend/tests/{conftest,test_auth}.py`, `backend/requirements*.txt`, `backend/pytest.ini`

- **Models:** `User`, `Card`, `TradableClass`, `Item`, `CustodyEvent`, `Order`, `Trigger`, `Trade` and `PriceReference`, with the fields from the spec and the Global Constraints.
- **Item statuses:** `not_in_vault`, `in_transit`, `pending_review`, `awaiting_seller`, `in_vault`, `shipping_out`, `shipped`, `returned`.
- **Auth routes:** `POST /auth/signup {email, password, confirm_adult}`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`.
- **Tests:** signup sets the cookie; duplicate email gives 409; `confirm_adult=false` gives 422; a wrong password gives 401; `/auth/me` without a cookie gives 401; passwords under 10 characters give 422.

### Task 2: Grading client and the scan-to-portfolio flow (phase 2)
**Files:** `backend/app/services/grading.py`, `backend/app/routers/cards.py`, `backend/tests/test_cards.py`

- **Interface:** `GradingClient.predict(front, back, category, hint, seller_id) -> dict` via HTTP to Dorothy, sending the `X-Service-Key` and `X-Seller-Id` headers. A `FakeGradingClient` covers tests.
- `POST /cards/scan` (multipart) returns the prediction and stores the photos, with no item created yet. `POST /cards` `{scan_id, card_identity_confirmed}` upserts the `Card` and creates an `Item` (status `not_in_vault`, basis `DOROTHY-PSA`, the predicted grade). `GET /cards/mine` returns the portfolio with cost basis, value and gain. `PATCH /cards/{id}` `{cost_basis_cents}`.
- **Tests:**
  - a scan returns the prediction with `basis` `dorothy_estimate`
  - a `retake_photos` result can't be added
  - adding creates a `not_in_vault` item
  - another user's item gives 403
  - Dorothy being down gives 502 with a message

### Task 3: Payments gateway (phase 3)
**Files:** `backend/app/services/payments.py`, `backend/app/routers/payments.py`, `backend/tests/test_payments.py`

- **Interface:** `PaymentGateway` with `ensure_customer`, `setup_intent`, `authorize(customer, pm, amount) -> intent_id`, `capture(intent_id, amount)`, `cancel(intent_id)`, `onboarding_link(user) -> url`, `account_ready(account_id) -> bool`, `transfer(amount, account_id, intent_id) -> id`.
- `StripeGateway` uses the `stripe` SDK in manual-capture mode. `FakeGateway` keeps authorizations in memory. It honors `pm_fake_decline` and can be told to fail a capture.
- **Routes:** `POST /payments/setup-intent`, `POST /payments/method {payment_method_id}`, `POST /payments/seller-onboarding`, `GET /payments/status`, and `POST /payments/webhook` (signature verified, idempotent by event id).
- **Tests:**
  - authorize, capture a smaller amount, then cancel
  - a declined card raises `PaymentDeclined`
  - a webhook with a bad signature gives 400
  - a repeated event id is processed once

### Task 4: Matching engine, orders, triggers, prices (phase 3)
**Files:** `backend/app/services/matching.py`, `backend/app/services/prices.py`, `backend/app/routers/market.py`, `backend/app/realtime.py`, `backend/tests/{test_matching,test_market}.py`

- **Interface:** `Exchange.place_order(user, class_id, side, price_cents, item_id=None) -> Order` and `Exchange.place_trigger(...)`.
- **Matching:** price-time priority. The fill price is the resting order's price. A buyer whose limit is above the fill price is captured only the fill price. A capture failure marks the buy `payment_failed` and the match is retried with the next buyer. On a fill: transfer the seller's share, move the item to the buyer, write custody and trade rows, then evaluate triggers on the new last price.
- **Market routes:** `GET /market/classes` (last price, bid, ask, 24-hour change), `GET /market/classes/{id}` (book, trade history, reference price), `POST /market/orders`, `DELETE /market/orders/{id}` (cancels the authorization), `POST /market/triggers`, `DELETE /market/triggers/{id}`, and WebSocket `/ws/market/{class_id}`.
- **Tests:**
  - Review Focus 1–4
  - a fee of 3% rounded half up (for example 1050 cents gives a 32 cent fee)
  - buying from yourself is rejected
  - an order on a class with no sellers rests
  - cancelling releases the authorization
  - a trigger expires after 7 days
  - a resting order leaves the book when its item ships out

### Task 5: Vault operations and admin (phase 4)
**Files:** `backend/app/services/vault.py`, `backend/app/services/certs.py`, `backend/app/routers/{vault,admin}.py`, `backend/tests/test_vault.py`

- **Flow:**
  1. `POST /vault/intake {item_id}` (admins only in demo mode) sets the item to `in_transit` and returns an `intake_code`.
  2. Staff `POST /admin/vault/checkin` (multipart: intake code, front and back photos, optional cert record for slabs) calls Dorothy's `verify-intake` or `verify-slab` and sets `pending_review`.
  3. Staff `POST /admin/vault/{item}/decision {approve|reject|flag}`. On approve: if the final grade is lower than predicted, the item goes to `awaiting_seller`; otherwise it goes to `in_vault` with its class assigned.
  4. The seller calls `POST /vault/{item}/accept` or `/return`. Items unanswered after 7 days are auto-returned by a sweep function.
- **Other routes:** `POST /vault/{item}/ship-out` (403 in demo mode), and `POST /admin/reset` (Review Focus 5).
- **Tests:** each transition, an illegal transition gives 409, non-admins get 403, and Review Focus 5.

### Task 6: Frontend
**Files:** `frontend/` (Next.js app): `lib/api.ts` and the pages `/`, `/signup`, `/login`, `/scan`, `/portfolio`, `/market`, `/market/[id]`, `/orders`, `/account` (payment method and seller onboarding), `/admin/vault`, `/admin`, plus the demo banner and brand styles.
- `npm run build` succeeds, and `npx tsc --noEmit` is clean.

### Task 7: Run it all together, document, review, ship
- **Run it all:** `docker-compose.yml` with backend, frontend, Postgres and Dorothy; `.env.example`; an `app.seed` script that creates the admin and demo users.
- **Docs and CI:** a README update with how to run the demo beta, and CI running backend `pytest` plus the frontend build.
- **Smoke test:** start the backend with the fake gateways, then sign up, scan, check in, list, buy and reset through the API.
- **Ship:** final review, fixes, a pull request, merge.
