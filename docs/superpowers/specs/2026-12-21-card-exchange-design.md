# Card Exchange — Design

**Date:** 2026-12-21
**Status:** Draft for approval
**Repos:** `card-exchange` (new) · `dorothy-guardian-core` (grading service added)

## 1. Intent

A real-money exchange for graded and gradable trading cards (sports and Pokémon) that trades like a cryptocurrency exchange: live prices, order books, buy/sell limits, high/low price triggers, and automatic purchases.

Dorothy, Storm Cellar Security's AI, is the grading brain. It predicts PSA and SGC grades from photos and verifies cards when they physically arrive. That gives buyers a grade they can trust on cards they never see in person.

Cards live in a **vault**. Once a card has been checked in, trades only change who owns it, so they settle instantly. Cards ship out only when an owner asks.

The beta is a **demo beta** on **Stripe in test mode** (see §8.7). The design must reach real money by swapping keys and completing Stripe's review, without a rewrite.

## 2. Goals

- Scan a card (front and back photos). Get a Dorothy prediction on both the PSA and SGC scales, with sub-scores and reasons, within about 30 seconds.
- Track a live price for every tradable class (card × grading company × grade). Show a chart, the last trade, best bid and ask, and an external market reference.
- Place buy and sell limit orders. Set high and low triggers (take-profit, stop-loss, buy-the-dip). Orders fill automatically when matched.
- Take real payments and pay sellers through Stripe Connect. Use test mode in the beta.
- Run a vault intake flow: mail-in, a check-in photo, Dorothy comparison and fake/tamper flags, the final grade, and the seller's accept-or-return choice.
- Verify slabbed PSA and SGC cards by certification number.
- Show a portfolio: holdings, cost basis, current value, gain or loss, and order history.

## 3. Non-goals (beta)

- Card types beyond sports and Pokémon.
- Native mobile apps. The web app must work well on a phone browser, including camera upload.
- Margin, shorting, lending, or any trading on credit.
- Fractional ownership of a card.
- Submitting cards to PSA or SGC for real grading on a user's behalf. Possible later.
- International users. The beta is US only.

## 4. Anti-goals (failure even if it "works")

- **Presenting a Dorothy estimate as a PSA or SGC grade.** Every raw-card grade must read "Dorothy estimate, PSA scale" (or SGC). Never just "PSA 9". Using PSA or SGC names or logos beyond describing a slab's real certification is out.
- **The platform holding customer money itself.** Funds sit with Stripe, never in a Storm Cellar Security bank account or an internal cash ledger. This avoids money-transmitter licensing.
- **A trade settling on a card that isn't physically in the vault.**
- **Auto-buy spending money the buyer didn't authorize.** Every automatic purchase must be covered by an explicit, capped authorization the buyer gave.
- **A grading or trading bug that weakens Dorothy's security product.** They are separate apps with separate data.

## 5. Constraints

- **Stack:** same as Dorothy so one person can maintain both. Python FastAPI, SQLAlchemy, Alembic, httpx, Next.js 16 with React 19, and Docker Compose.
- **AI:** OpenRouter with `openai/gpt-6-luna`, which accepts images. This is the model the Dorothy migration set up. The model is swappable via `MODEL_NAME`.
- **Payments:** Stripe Connect (Express accounts for sellers). Test mode throughout the beta.
- **Dorothy repo state:** the grading service is added on a fresh branch from GitHub `main`, delivered as a pull request. The owner has uncommitted local work and a diverged local `main`, and neither may be touched.
- **Price data:** depends on third-party sources that are paid or need approval (see §8.3). The design must work with whichever source is approved and degrade cleanly if a source is missing.

## 6. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | **Dorothy as a grading service.** A separate exchange app calls new grading endpoints on Dorothy over HTTP. | One Dorothy improved in one place. Its security knowledge can also watch the exchange. Costs two deployments, and grading pauses if Dorothy is down (trading continues). |
| B | Copy of Dorothy embedded in the exchange | One deployment, but two Dorothys drift apart. |
| C | Exchange built inside the Dorothy repo | One codebase, but it mixes a money marketplace into the security product, so a breach in one exposes the other. Harder to explain to clients and to Stripe's reviewers. |

The owner chose A.

**Custody model:** the owner delegated this choice. **Vault** was chosen over direct seller-to-buyer shipping because it is the only model that gives crypto-like instant settlement, and it gives Dorothy a second role in physical verification. With direct shipping, every trade would take days and disputes would land on the platform.

## 7. Decisions made with the owner

- Real money, beta tested on Stripe (test mode).
- Vault custody (delegated to Claude; see §6).
- Grading standards: PSA and SGC. Dorothy predicts both scales for raw cards. Slabbed cards are verified by certification number, not re-graded.
- Card types: sports cards and Pokémon.
- Architecture: Dorothy as a grading service (approach A).
- Build order: (1) Dorothy grading service → (2) exchange basics → (3) trading with Stripe → (4) vault operations. All four are required for beta.
- A new GitHub repository for the exchange.
- **Demo beta:** Stripe test money, and only the owner's own cards are in the vault (see §8.7).
- **The owner runs the vault** and is its only staff member in the beta.
- **Platform fee: 3%, paid by the seller**, deducted from the seller's proceeds via Stripe's application fee.

## 8. Design

### 8.1 System shape

```
[Browser / phone] ──> card-exchange frontend (Next.js)
                          │
                          ▼
                   card-exchange backend (FastAPI)
                    │      │        │         │
     Dorothy grading API   Stripe   Price     PSA/SGC cert
  (dorothy-guardian-core)  Connect  sources   lookups
                    │
               OpenRouter (vision model)
```

The exchange backend owns users, cards, orders, the ledger of ownership, and Stripe. Dorothy owns grading judgements only and stores no exchange data. The two authenticate with a shared service key sent in a header and rotated through env settings.

### 8.2 Phase 1 — Dorothy grading service

New endpoints in `dorothy-guardian-core`. They require the service key and are rate limited.

- `POST /grading/predict`: input is front and back images (JPEG or PNG, max 10 MB each), an optional card identity hint, and a category (`sports` | `pokemon`). It returns:
  - the identified card: name, set, year, number, variant, with a confidence score
  - a **PSA-scale** prediction: a 1–10 grade with half points where PSA uses them, plus sub-scores for centering (front and back ratios), corners, edges and surface, and a confidence score
  - an **SGC-scale** prediction: a 1–10 grade, including Pristine 10
  - plain-language reasons tied to each company's published standards, for example "Front centering 60/40 is within PSA 9 tolerance"
  - flags: possible reprint or counterfeit, trimming, recoloring, photo quality too low to judge
- `POST /grading/verify-intake`: input is the seller's original photos, the vault check-in photos, and the original prediction. It returns a same-card match (yes, no or uncertain, with reasons), changes in condition, tamper or counterfeit flags, and the final PSA and SGC predictions.
- `POST /grading/verify-slab`: input is slab photos and the certification number record (as fetched by the exchange). It returns whether the label, card and certification record agree, plus signs of a slab being opened, resealed or faked.

**Grading knowledge:** a new knowledge file holds summaries of PSA's and SGC's published grading standards (centering tolerances per grade, corner, edge and surface criteria) and common counterfeit tells for sports and Pokémon cards. It is loaded into the grading prompt. The security chat persona and prompt are not changed. Grading uses its own focused system prompt in Dorothy's voice.

**Output discipline:** responses are structured JSON validated against a schema. If the model returns invalid output, the service retries once and then returns `needs_human_review`. Photo-quality failures return actionable guidance ("retake in even light; back photo is blurred").

**Accuracy benchmark:** before phase 3 starts, Dorothy is scored on a set of cards whose real PSA or SGC grades are known (gathered from public certification images; see §10). The pass mark is set with the owner after the first measurement. Grading quality is the riskiest part of the project.

### 8.3 Phase 2 — Exchange basics

**Accounts:** email sign-up, login, sessions (same pattern as Dorothy's auth), and an age check (18+). Seller onboarding happens in phase 3 through Stripe.

**Catalog:** cards are identified by category, set, year, number and variant. Pokémon catalog data comes from a public Pokémon card database. Sports catalog data is built up as cards are scanned, with Dorothy's identification confirmed by the user.

**Tradable class:** card × grading basis × grade. A grading basis is one of:
- `PSA` (a real PSA slab, certification verified)
- `SGC` (a real SGC slab, certification verified)
- `DOROTHY-PSA` (a raw card with a Dorothy final grade on the PSA scale)

Each class has its own order book and price chart. Raw cards trade on the Dorothy-PSA scale only, so a card isn't listed twice. Its SGC-scale prediction is shown for information.

**Scanning flow:** take photos in the browser (or upload them), send them to Dorothy, show the prediction, confirm the card's identity, and add it to "My cards" as **Not in vault**. Cards that aren't in the vault can be tracked and price-watched but not sold.

**Prices:** each class shows:
- an **exchange price**: last trade, best bid, best ask, and 24-hour change, live over a WebSocket
- a **market reference**: recent sold prices for that card and grade from external sources, refreshed on a schedule

Candidate sources: PriceCharting's API (paid, has graded prices), eBay APIs (sold-listing data needs eBay approval), and a Pokémon card database's raw prices. Phase 2 starts by confirming which sources are obtainable. The integration uses one `PriceSource` interface so sources can be added or swapped. A class with no reference data shows "No market reference yet" and trades on the exchange price alone.

**Portfolio:** holdings by status (not in vault, in transit, in vault, shipping out), cost basis, current value at the last exchange trade (falling back to the market reference), and gain or loss.

### 8.4 Phase 3 — Trading with Stripe

**Order types:**
- **Limit buy / limit sell:** price, quantity 1 (each card is a unique physical item, but cards in the same class are interchangeable for matching).
- **Triggers:** "buy if the price falls to X", "sell if the price rises to Y", "sell if the price falls to Z" (stop-loss). When triggered, a trigger becomes a limit order at the user's chosen price.
- **Auto-buy:** a standing buy trigger with a price cap and an expiry date.

The trigger price is the last exchange trade, so external prices can't trigger real-money orders.

**Matching:** price-time priority per class, in a single-writer matching loop per class so two orders can't fill against the same card. Every fill is an atomic database transaction: card ownership moves, the order status updates, and a ledger entry is written.

**Money flow (Stripe Connect):**
- Sellers onboard through Stripe Connect Express (identity and bank details handled by Stripe) before their first sell order.
- When a buy order is placed, the buyer's card is **authorized for the order's maximum price** (a manual-capture PaymentIntent). The order can't fill unless that authorization is live. This is what makes auto-buy safe: nothing is charged beyond what the buyer authorized.
- On a fill, the exchange captures the fill amount. The rest of the hold is released. The seller's share, minus the platform fee, is transferred to their connected account.
- Card authorizations expire after about 7 days. Orders longer than that are re-authorized before expiry. If the bank requires buyer action (3-D Secure), the order is paused and the buyer is notified to approve. Orders never fill without a valid authorization.
- **Refunds and disputes:** a card that can't be delivered from the vault triggers an automatic refund. Card disputes are handled in the Stripe dashboard in the beta.

**Fees:** 3% of the sale price, paid by the seller. It is deducted from the seller's transfer via Stripe's application fee. The buyer pays the listed price with no added fee.

**Notifications:** email when an order fills, a trigger fires, an authorization needs approval, or a card checks in. In-app toasts while the user is online.

### 8.5 Phase 4 — Vault operations

**Mail-in:** the seller requests a shipping label (beta: the address and instructions are shown, and the seller buys postage) and gets an intake ID to include in the package.

**Check-in (staff screen):**
1. Scan the intake ID.
2. Photograph the card front and back in a light box.
3. Raw cards go to Dorothy's `verify-intake`. Slabs get a certification lookup, then `verify-slab`.
4. Staff see Dorothy's result next to the seller's original photos and approve, flag, or reject.
5. If the final grade is lower than predicted, the seller has 7 days to **accept** (the card is listed at the final grade) or **return** (shipped back). The seller pays return postage. There is no return fee in the beta (Claude's call).
6. If approved, the card status becomes **In vault** and it can be listed.

**Suspected counterfeits** are held and reviewed by a person, never auto-rejected.

**Ship-out:** an owner requests delivery and pays shipping and insurance. The card is removed from all order books immediately. Staff mark it shipped with tracking.

**Audit trail:** every custody event (received, photographed, graded, moved, shipped) is logged with time, staff member and photos.

### 8.6 Security (Dorothy's home turf)

- The service key between the exchange and Dorothy. HTTPS everywhere outside local development.
- No card numbers touch the exchange. Stripe Elements and Checkout handle them.
- Rate limits on login, scanning, and order placement.
- An admin role for vault staff. Every action is audited.
- Stripe webhooks are signature-verified and idempotent.
- Uploaded images are validated (type, size) and stored outside the web root with random names.

### 8.7 Demo beta

- **Money:** Stripe test mode end to end. Testers use Stripe's test card numbers. No real charges or payouts.
- **Cards:** only cards the owner physically owns go into the vault. The owner checks them in through the normal phase 4 flow, so check-in, Dorothy verification and certification lookups get real use.
- **Seeding:** the owner lists the vaulted cards from their own account. Testers buy them with test money and trade them among themselves, so order books, triggers and auto-buy see real activity.
- **No ship-out:** the ship-out request is disabled in the beta (shown as "Available at launch"). Demo ownership never becomes a claim on a physical card.
- **Mail-in by testers:** disabled in the beta. Testers can scan their own cards to get a Dorothy grade and price tracking (the "Not in vault" status), but can't send them in or sell them.
- **Banner:** every page shows "Demo beta: test money, demo ownership."
- **Reset:** an admin action wipes trades, orders and demo ownership, returning all vaulted cards to the owner's account between test rounds.
- **Going live:** turn on live Stripe keys, mail-in and ship-out, and remove the banner. Before real customer cards arrive, the owner sorts out vault insurance and a mailing address (see §10).

## 9. Left to the builder

- Database choice for beta: SQLite like Dorothy, or Postgres. Postgres is recommended because matching needs safe concurrent writes.
- Image storage: local disk in development, object storage (for example S3 or R2) in deployment.
- WebSocket implementation details, chart library, and UI layout and design.
- Exact JSON schemas for the grading endpoints.
- Test strategy: unit tests for matching and the ledger, Stripe test-mode integration tests, and a grading benchmark harness.
- Deployment target.

## 10. Resolved after builder review

- **Beta money and cards:** demo beta (owner). See §8.7.
- **Vault operator:** the owner, at their location (owner).
- **Platform fee:** 3%, paid by the seller (owner).
- **Price data budget:** not answered. Claude's call: the beta starts with free sources only. That means exchange trade prices plus raw Pokémon prices from a public card database. PriceCharting's paid API (graded prices) plugs in through the `PriceSource` interface when the owner decides to subscribe. In a demo beta with the owner's own cards, an external graded reference is helpful but not essential.
- **Repo:** private `card-exchange` under the Storm-Cellar-Security GitHub organization (Claude's call).
- **Return fee:** none in the beta (Claude's call).

**Before going live (not needed for the demo beta):** vault insurance for customer cards, a mailing address for mail-in, Stripe live-mode review, and terms of service covering custody and estimated grades.
