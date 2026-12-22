# Phase 1: Dorothy Grading Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add three authenticated grading endpoints to Dorothy. They predict PSA- and SGC-scale grades from card photos, verify a card at vault intake, and verify a slab against its certification record.

**Architecture:** A self-contained `app/grading/` package inside `dorothy-guardian-core`:
- schemas that enforce the real PSA and SGC grade scales
- an image validator
- a vision client for OpenRouter's chat-completions API
- a service that builds prompts, validates the model's JSON, and retries once
- a FastAPI router protected by a shared service key and a rate limit

The security chat (`agent.py`, `system-prompt.md`) is not touched.

**Tech Stack:** Python 3.12, FastAPI, pydantic v2, pydantic-settings, httpx, python-multipart, slowapi. Tests: pytest, pytest-asyncio, and httpx `MockTransport` (no live API calls in tests).

**Spec:** `/home/viaprotego/card-exchange/docs/superpowers/specs/2026-12-21-card-exchange-design.md` (§5, §8.1, §8.2, §8.6)

## Global Constraints

- **Repo and branch:** work in `dorothy-guardian-core` in a **new git worktree** on branch `grading-service`, created from `origin/openrouter-migration` (PR #16, not yet merged). Never touch the owner's main checkout at `/home/viaprotego/dorothy-guardian-core`: it has uncommitted work and a diverged local `main`. Open the PR with base `openrouter-migration`, and retarget it to `main` after #16 merges.
- **Model:** `settings.model_name` (default `openai/gpt-6-luna`) via `settings.openai_base_url` (default `https://openrouter.ai/api/v1`). Send no `temperature` (unsupported by GPT-6). Use `max_tokens: 8000` and `response_format: {"type": "json_object"}`.
- **Do not modify** `backend/app/agent.py`, `backend/app/tools.py` or `system-prompt.md`.
- **PSA scale:** 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 10. There is no 9.5.
- **SGC scale:** 1 to 9.5 in half steps, then 10. A 10 carries a label of `PRISTINE` or `GEM_MINT`. Below 10 the label is `null`.
- **Copy rule:** every grade the service returns is an estimate. Response models carry `basis: "dorothy_estimate"`. API docs and reasons must never state a grade as "PSA 9" without "estimate".
- **Images:** JPEG or PNG only, checked by magic bytes, not file extension. Maximum **10 MB** each (`10 * 1024 * 1024`).
- **Categories:** `sports` | `pokemon`.
- **Auth:** header `X-Service-Key`, compared in constant time. If `GRADING_SERVICE_KEY` is empty, every grading endpoint returns **503** (closed by default, never open).
- **Rate limit:** `GRADING_RATE_LIMIT`, default `30/minute`, per client IP.
- **Dorothy stores nothing:** no database writes and no image files saved to disk.

## Review Focus

1. **The model returns a grade off the real scale** (for example PSA 9.5) **or invalid JSON.** Retry once, then return `status: "needs_human_review"`. Never pass the bad grade through. (Task 1 tests the scale; Task 4 tests the retry.)
2. **A non-image file renamed `.jpg`, or an 11 MB photo.** Return 415 or 413 with a clear message before any model call. (Tasks 2 and 6.)
3. **The service key is missing, wrong, or unset on the server.** Return 401, 401 and 503 respectively. A blank server key must never mean open access. (Task 6.)
4. **OpenRouter times out or returns a 5xx.** Return 502 "Grading model unavailable" within the timeout, not a hang or a 500 with a stack trace. (Tasks 3 and 6.)
5. **The photo is too blurry or dark to grade.** Return `status: "retake_photos"` with guidance and **no** grade. A guessed grade on a bad photo would mislead buyers. (Task 4.)

---

### Task 1: Worktree, test tooling and grading schemas

**Files:**
- Create: `backend/app/grading/__init__.py` (empty), `backend/app/grading/schemas.py`
- Create: `backend/requirements-dev.txt` (`-r requirements.txt`, `pytest>=8`, `pytest-asyncio>=0.24`)
- Create: `backend/pytest.ini` (`[pytest]`, `testpaths = tests`, `asyncio_mode = auto`)
- Create: `backend/tests/__init__.py`, `backend/tests/grading/__init__.py`, `backend/tests/grading/test_schemas.py`
- Modify: `backend/requirements.txt` (add `python-multipart>=0.0.9` and `slowapi>=0.1.9`)
- Modify: `.github/workflows/blank.yml`, backend job: install `requirements-dev.txt`, and add `- run: pytest -q` after the import check

**Interfaces:**
- Produces (all in `app.grading.schemas`):
  - `Category = Literal["sports", "pokemon"]`
  - `PSA_GRADES: frozenset[float]`, `SGC_GRADES: frozenset[float]` (the values in Global Constraints)
  - `CardIdentity(name: str, set_name: str | None, year: int | None, number: str | None, variant: str | None, confidence: float)`
  - `SubScores(centering_front_lr: int, centering_front_tb: int, centering_back_lr: int, centering_back_tb: int, corners: float, edges: float, surface: float)`. The centering fields are the larger side's percentage (50–100). Corners, edges and surface are scored 1–10.
  - `PSAPrediction(grade: float, sub_scores: SubScores, confidence: float, reasons: list[str])`. Grade must be in `PSA_GRADES`, and `reasons` needs at least one item.
  - `SGCPrediction(grade: float, label: Literal["PRISTINE", "GEM_MINT"] | None, sub_scores: SubScores, confidence: float, reasons: list[str])`. Grade must be in `SGC_GRADES`. A label is required when grade == 10 and forbidden otherwise.
  - `GradeFlags(possible_counterfeit: bool = False, possible_reprint: bool = False, trimming: bool = False, recoloring: bool = False, photo_quality_too_low: bool = False)`
  - `Status = Literal["ok", "needs_human_review", "retake_photos"]`
  - `PredictResult(status: Status, basis: Literal["dorothy_estimate"] = "dorothy_estimate", card: CardIdentity | None, psa: PSAPrediction | None, sgc: SGCPrediction | None, flags: GradeFlags, photo_guidance: str | None)`. A model validator requires `card`, `psa` and `sgc` when status is `ok`, and requires them to be `None` otherwise.
  - `IntakeResult(status: Status, basis: ..., same_card: Literal["yes", "no", "uncertain"] | None, match_reasons: list[str], condition_changes: list[str], flags: GradeFlags, psa: PSAPrediction | None, sgc: SGCPrediction | None, photo_guidance: str | None)`
  - `SlabResult(status: Status, verdict: Literal["consistent", "inconsistent", "uncertain"] | None, label_matches_record: bool | None, card_matches_record: bool | None, tamper_signs: list[str], photo_guidance: str | None)`
  - Every confidence field is constrained to `0.0 <= x <= 1.0`.

- [ ] **Step 1: Create the worktree and install**

```bash
cd /home/viaprotego/dorothy-guardian-core && git fetch origin
git worktree add -b grading-service /home/viaprotego/dorothy-grading-service origin/openrouter-migration
cd /home/viaprotego/dorothy-grading-service/backend && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt pytest pytest-asyncio
```

All later commands run from `/home/viaprotego/dorothy-grading-service/backend` with `.venv/bin/` on the path.

- [ ] **Step 2: Write the failing tests** in `tests/grading/test_schemas.py`

```python
def test_psa_rejects_9_5(): with pytest.raises(ValidationError): PSAPrediction(grade=9.5, ...)
def test_psa_accepts_8_5_and_10(): ...  # both construct
def test_sgc_accepts_9_5(): ...
def test_sgc_10_requires_label(): ...   # label=None, grade=10 -> ValidationError
def test_sgc_label_forbidden_below_10(): ...  # grade=9, label="PRISTINE" -> ValidationError
def test_confidence_out_of_range_rejected(): ...  # confidence=1.2
def test_reasons_required(): ...  # reasons=[] -> ValidationError
def test_ok_result_requires_predictions(): ...  # PredictResult(status="ok", psa=None, ...) -> ValidationError
def test_retake_result_forbids_grades(): ...  # status="retake_photos" with psa set -> ValidationError
def test_basis_is_dorothy_estimate(): assert PredictResult(status="retake_photos", ...).basis == "dorothy_estimate"
```

Use a `sub_scores()` helper fixture for valid `SubScores`.

- [ ] **Step 3:** Run `pytest tests/grading/test_schemas.py -q`. Expected: FAIL (`ModuleNotFoundError: app.grading.schemas`).
- [ ] **Step 4: Implement `schemas.py`** with pydantic v2 `field_validator` and `model_validator(mode="after")`. Use `Field(ge=0, le=1)` for confidence and `Field(min_length=1)` for reasons.
- [ ] **Step 5:** Run `pytest -q`. Expected: 10 passed.
- [ ] **Step 6: Commit**

```bash
git add backend/app/grading backend/tests backend/pytest.ini backend/requirements*.txt .github/workflows/blank.yml
git commit -m "Add grading schemas enforcing PSA and SGC scales, plus pytest in CI"
```

---

### Task 2: Image validation

**Files:**
- Create: `backend/app/grading/images.py`
- Test: `backend/tests/grading/test_images.py`

**Interfaces:**
- Produces:
  - `MAX_IMAGE_BYTES = 10 * 1024 * 1024`
  - `class ImageRejected(Exception)` with attributes `status_code: int` (413 or 415) and `detail: str`
  - `validate_image(data: bytes, field: str) -> str`. Returns the mime type (`"image/jpeg"` | `"image/png"`). Raises `ImageRejected`. `field` names the form field in the message, for example `"front: file is not a JPEG or PNG image"`.
  - `to_data_url(data: bytes, mime: str) -> str` → `"data:image/jpeg;base64,..."`

- [ ] **Step 1: Write the failing tests:**
  - `test_jpeg_detected` uses bytes starting `b"\xff\xd8\xff"` → `"image/jpeg"`
  - `test_png_detected` uses bytes starting `b"\x89PNG\r\n\x1a\n"` → `"image/png"`
  - `test_exe_renamed_rejected_415` uses `b"MZ\x90\x00"` → 415, and the message contains `"front"`
  - `test_empty_rejected_415`
  - `test_oversize_rejected_413` uses `MAX_IMAGE_BYTES + 1` bytes with a JPEG header
  - `test_exact_max_accepted`
  - `test_data_url_roundtrip` decodes the base64 and compares
- [ ] **Step 2:** Run `pytest tests/grading/test_images.py -q`. Expected: FAIL (import error).
- [ ] **Step 3: Implement `images.py`.** Check size first, then magic bytes.
- [ ] **Step 4:** Run `pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "Validate grading uploads by magic bytes and 10 MB cap"`

---

### Task 3: Vision client for OpenRouter

**Files:**
- Create: `backend/app/grading/client.py`
- Modify: `backend/app/config.py` (add `grading_service_key: str = ""`, `grading_rate_limit: str = "30/minute"`, `grading_timeout_seconds: float = 90.0`)
- Modify: `backend/.env.example` (add `GRADING_SERVICE_KEY=` with a comment to generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`, and `GRADING_RATE_LIMIT=30/minute`)
- Test: `backend/tests/grading/test_client.py`

**Interfaces:**
- Consumes: `settings` from `app.config`
- Produces:
  - `class ModelUnavailable(Exception)`: raised on timeouts, connection errors and HTTP status ≥ 500
  - `class VisionClient` with `__init__(self, transport: httpx.AsyncBaseTransport | None = None)` and `async def complete_json(self, system: str, content: list[dict]) -> str`. It returns the assistant message's raw `content` string. `content` is an OpenAI-style parts list (`{"type": "text", ...}` and `{"type": "image_url", "image_url": {"url": data_url}}`).

- [ ] **Step 1: Write the failing tests** using `httpx.MockTransport`:
  - `test_request_shape`: the captured request body has `model == settings.model_name`, `response_format == {"type": "json_object"}` and `max_tokens == 8000`. There is **no** `"temperature"` key, `messages[0].role == "system"`, and the `Authorization` header is `"Bearer <key>"`. The request is a POST to `{openai_base_url}/chat/completions`.
  - `test_returns_message_content`: the mock returns `{"choices":[{"message":{"content":"{\"a\":1}"}}]}` → `'{"a":1}'`.
  - `test_5xx_raises_model_unavailable`: a 503 response raises `ModelUnavailable`.
  - `test_timeout_raises_model_unavailable`: the mock handler raises `httpx.ReadTimeout`.
  - `test_4xx_raises_http_error`: a 400 raises `httpx.HTTPStatusError`. This is a caller or config bug, not an outage, so it isn't treated as `ModelUnavailable`.
- [ ] **Step 2:** Run `pytest tests/grading/test_client.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement `client.py`** with `httpx.AsyncClient(transport=..., timeout=settings.grading_timeout_seconds)`, and add the config fields.
- [ ] **Step 4:** Run `pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "Add OpenRouter vision client for grading"`

---

### Task 4: Grading knowledge, prompts and `predict`

**Files:**
- Create: `knowledge/grading-standards.md`. Summarize PSA's and SGC's published standards in the builder's own words, with PSA's grading scale and SGC's grading scale pages as sources:
  - per-grade centering tolerances (front and back) for both companies
  - corner, edge and surface criteria per grade band
  - SGC's Pristine 10 versus Gem Mint 10
  - common counterfeit and alteration tells for vintage and modern sports cards and for Pokémon (holo pattern, font, card stock and light test, trimming, recoloring)
  - Cite the source URLs at the top of the file.
- Create: `backend/app/grading/prompts.py`, `backend/app/grading/service.py`
- Test: `backend/tests/grading/test_service_predict.py`

**Interfaces:**
- Consumes: `VisionClient.complete_json`, `to_data_url`, and the schemas from Task 1
- Produces:
  - `prompts.load_standards() -> str` reads `knowledge/grading-standards.md`. It finds the file next to the repo root or at `/app/knowledge/`, the same fallback pattern as `config.load_system_prompt`. It raises `FileNotFoundError` with the path if neither exists.
  - `prompts.predict_system_prompt() -> str` contains Dorothy's grading voice, the full standards, the exact JSON shape of `PredictResult` (minus `basis`), and these rules:
    - grades only from the allowed scales
    - set `flags.photo_quality_too_low`, with `photo_guidance` and no grades, when the photos can't be judged
    - reasons must cite the standard
    - grades are estimates
  - `class GradingService(client: VisionClient)` with `async def predict(self, front: bytes, back: bytes, front_mime: str, back_mime: str, category: Category, hint: str | None) -> PredictResult`
  - `get_grading_service() -> GradingService`, a FastAPI dependency returning a module-level instance

**Behavior of `predict` (also used by Task 5's methods via a shared `_ask(system, content, model_cls)` helper):**
1. Call the model and parse the JSON into the result model. Force `basis` to `"dorothy_estimate"` whatever the model sent.
2. If the parse or validation fails, call once more with the validation error text appended as a user message ("Your last answer was invalid: ... Reply again with valid JSON only."). If that fails too, return a result with `status="needs_human_review"` and no grades.
3. If the model set `flags.photo_quality_too_low`, return `status="retake_photos"`, keeping `photo_guidance` (default "Retake both photos in even light, card flat, filling the frame.") and stripping any grades.
4. `ModelUnavailable` propagates. The router maps it to 502.

- [ ] **Step 1: Write the failing tests** with a `FakeClient` that returns queued strings and records calls:
  - `test_valid_answer_returns_ok`: a valid PSA 8 / SGC 8.5 JSON → `status == "ok"`, `psa.grade == 8`
  - `test_off_scale_grade_retried_then_accepted`: first answer PSA 9.5, second valid → `ok`, with 2 calls, and the second call's messages contain "invalid"
  - `test_two_bad_answers_needs_human_review`: `"not json"` twice → `needs_human_review`, `psa is None`
  - `test_photo_quality_low_returns_retake`: the model sets `photo_quality_too_low: true` and includes grades → `retake_photos`, `psa is None`, `photo_guidance` set
  - `test_basis_forced`: the model sends `"basis": "psa"` → the result basis is `"dorothy_estimate"`
  - `test_images_sent_as_data_urls`: the first call's content has 2 `image_url` parts starting `data:image/jpeg;base64,`, and the text part contains the category and the hint
  - `test_system_prompt_contains_standards`: `predict_system_prompt()` includes the text of `load_standards()` and the string `"9.5"` in the context of "PSA has no 9.5"
- [ ] **Step 2:** Run `pytest tests/grading/test_service_predict.py -q`. Expected: FAIL.
- [ ] **Step 3: Write `knowledge/grading-standards.md`**, then implement `prompts.py` and `service.py`.
- [ ] **Step 4:** Run `pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "Add PSA/SGC grading knowledge and Dorothy grade prediction"`

---

### Task 5: Intake and slab verification

**Files:**
- Modify: `backend/app/grading/prompts.py`, `backend/app/grading/service.py`
- Test: `backend/tests/grading/test_service_verify.py`

**Interfaces:**
- Consumes: `GradingService._ask` and the schemas from Tasks 1 and 4
- Produces:
  - `prompts.intake_system_prompt() -> str`: compare the seller's photos to the vault photos. Decide same card (yes/no/uncertain) and list condition changes and flags. Give final PSA and SGC estimates from the **vault photos** (they're taken under controlled light and win any disagreement).
  - `prompts.slab_system_prompt() -> str`: check that the slab label, the card and the certification record agree, and list signs of tampering (resealed edges, label font, hologram, card shifted in the holder).
  - `GradingService.verify_intake(seller: tuple[bytes, bytes], vault: tuple[bytes, bytes], mimes: tuple[str, str, str, str], original: PredictResult) -> IntakeResult`. Images are sent in the order seller front, seller back, vault front, vault back, each preceded by a text part labeling it. `original` is included as JSON text.
  - `GradingService.verify_slab(front: bytes, back: bytes, mimes: tuple[str, str], cert_record: dict) -> SlabResult`. `cert_record` is passed through as JSON text, because the exchange fetches it from PSA or SGC (Dorothy makes no outbound certification lookups).
  - Same retry, review and retake behavior as `predict`.

- [ ] **Step 1: Write the failing tests:**
  - `test_intake_same_card_ok`
  - `test_intake_mismatch_returns_no_with_reasons`: `same_card == "no"`, `match_reasons` non-empty
  - `test_intake_images_labeled_in_order`: the text parts before each image read "Seller photo: front", "Seller photo: back", "Vault photo: front", "Vault photo: back"
  - `test_intake_invalid_twice_needs_review`
  - `test_slab_consistent`
  - `test_slab_cert_record_passed_as_json`: `json.dumps(cert_record)` appears in a text part
  - `test_slab_tamper_signs_returned`: `verdict == "inconsistent"`, `tamper_signs` non-empty
- [ ] **Step 2:** Run `pytest tests/grading/test_service_verify.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the two prompts and the two methods.
- [ ] **Step 4:** Run `pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "Add vault intake and slab verification to grading service"`

---

### Task 6: Grading API endpoints, auth and rate limit

**Files:**
- Create: `backend/app/grading/router.py`
- Create: `docs/grading-service.md`, covering the endpoints, auth header, form fields, response examples, the status meanings, the estimate copy rule, and how to set `GRADING_SERVICE_KEY`
- Modify: `backend/app/main.py`:
  - `app.include_router(grading_router)`
  - register slowapi (`app.state.limiter = limiter`, add its `RateLimitExceeded` handler)
  - add `/grading/predict`, `/grading/verify-intake` and `/grading/verify-slab` to the root endpoint list
- Test: `backend/tests/grading/test_router.py`

**Interfaces:**
- Consumes: `GradingService`, `get_grading_service`, `validate_image`, `ImageRejected`, `ModelUnavailable` and `settings`
- Produces (all `multipart/form-data`; every route depends on `require_service_key`):
  - `POST /grading/predict` takes fields `front`, `back` (files), `category` (`sports` | `pokemon`) and optional `hint` (str). Returns `PredictResult`.
  - `POST /grading/verify-intake` takes files `seller_front`, `seller_back`, `vault_front`, `vault_back` and the field `original` (a JSON string of a `PredictResult`). Returns `IntakeResult`.
  - `POST /grading/verify-slab` takes files `front`, `back` and the field `cert_record` (a JSON object string). Returns `SlabResult`.
  - `require_service_key(x_service_key: str | None = Header(None))`. It raises 503 "Grading service not configured" if `settings.grading_service_key` is empty, and 401 if the header is missing or doesn't match. It uses `secrets.compare_digest`.
  - `limiter = Limiter(key_func=get_remote_address)`. Routes are decorated with `@limiter.limit(lambda: settings.grading_rate_limit)`.
  - Error mapping:
    - `ImageRejected` → its status code and detail
    - invalid `category`, or malformed `original` / `cert_record` JSON → 422
    - `ModelUnavailable` → 502 "Grading model unavailable, try again shortly"

- [ ] **Step 1: Write the failing tests** with FastAPI `TestClient`. Override `get_grading_service` with a stub returning fixed results, and use monkeypatch to set `settings.grading_service_key = "k"`. Tiny valid JPEG bytes come from a fixture.
  - `test_predict_ok`: 200, `status == "ok"`
  - `test_missing_key_401` and `test_wrong_key_401`
  - `test_unconfigured_key_503`: the key is set to `""`, and even a request with a header gets 503
  - `test_non_image_415`: the `back` file is `b"MZ..."`, with a message naming `back`
  - `test_oversize_413`
  - `test_bad_category_422`
  - `test_model_unavailable_502`: the stub raises `ModelUnavailable`, and the response body doesn't contain "Traceback"
  - `test_verify_intake_ok`
  - `test_verify_intake_bad_original_json_422`
  - `test_verify_slab_ok`
  - `test_rate_limit_429`: monkeypatch the limit to `"2/minute"`, and the third request gets 429. Reset the limiter storage in a fixture.
  - `test_chat_routes_unchanged`: `GET /health` returns 200 and `"/chat"` is still in the `GET /` endpoints
- [ ] **Step 2:** Run `pytest tests/grading/test_router.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `router.py`, the `main.py` wiring and `docs/grading-service.md`.
- [ ] **Step 4:** Run `pytest -q && python -c "import app.main"`. Expected: all pass, and the import succeeds.
- [ ] **Step 5: Commit:** `git commit -m "Expose authenticated, rate-limited grading endpoints"`

---

### Task 7: Accuracy benchmark harness

**Files:**
- Create: `backend/scripts/grading_benchmark.py`
- Create: `backend/benchmarks/README.md`, explaining how to build the labeled set: public PSA and SGC certification images, at least 30 cards per category spread across grades, the owner's own slabs, and that real images are never committed
- Create: `backend/benchmarks/sample.csv`, with header `front,back,category,company,true_grade` and 2 example rows pointing at test fixtures
- Test: `backend/tests/grading/test_benchmark.py`

**Interfaces:**
- Consumes: `GradingService.predict` and `validate_image`
- Produces:
  - `load_cases(csv_path: Path) -> list[Case]`, where `Case(front: Path, back: Path, category: Category, company: Literal["PSA", "SGC"], true_grade: float)`. Paths are relative to the CSV.
  - `score(results: list[tuple[Case, PredictResult]]) -> Report`, where `Report(n: int, exact: float, within_half: float, within_one: float, needs_review: int, retake: int, by_company: dict[str, dict])`. Rates are calculated over `ok` results only, comparing to the `psa` or `sgc` grade that matches `company`.
  - CLI: `python -m scripts.grading_benchmark <csv> [--out report.json]` prints a table and writes JSON. It calls the live service, so it needs `OPENAI_API_KEY`.

- [ ] **Step 1: Write the failing tests:**
  - `test_load_cases_resolves_relative_paths`
  - `test_score_exact_and_within`: hand-built results with PSA true 8 → predicted 8, 8.5 and 10 give `exact == 1/3`, `within_half == 2/3` and `within_one == 2/3`
  - `test_score_excludes_review_and_retake_from_rates`, counted separately
  - `test_score_uses_matching_company`: an SGC case compares to `sgc.grade`
- [ ] **Step 2:** Run `pytest tests/grading/test_benchmark.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the script and add the README and sample.
- [ ] **Step 4:** Run `pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "Add grading accuracy benchmark harness"`

---

### Task 8: Push and open the pull request

- [ ] **Step 1:** Run the full suite and the import check from `backend/`: `pytest -q && python -c "import app.main"`. Expected: all pass.
- [ ] **Step 2:** Push and open the PR:

```bash
git push -u origin grading-service
gh pr create --repo Storm-Cellar-Security/dorothy-guardian-core --base openrouter-migration --head grading-service \
  --title "Add PSA/SGC grading service for the card exchange"
```

The PR body covers what the service does, the endpoints, that grades are labeled estimates, the env vars to set, that it's stacked on #16 and will be retargeted after #16 merges, and a test plan that includes running the benchmark once with a real key. End it with the Claude Code attribution line.
- [ ] **Step 3:** Remove the worktree only after the PR is open: `git -C /home/viaprotego/dorothy-guardian-core worktree remove /home/viaprotego/dorothy-grading-service`. Keep the branch.
