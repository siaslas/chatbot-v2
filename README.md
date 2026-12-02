# THRIVE Library Chatbot v2 (prototype)

Gated submissions + reliable retrieval for the THRIVE Central Florida literature review. See `plan.md` (design) and `CLAUDE.md` (rules for contributors).

## What's here
| Piece | Where | What it does |
|---|---|---|
| Layer 1 validation | `src/thrive_v2/validate.py`, `normalize.py` | Blocks missing/placeholder fields, bad links/areas, unsafe text, and duplicates (same source + same summary). Flags same-title / similar cases for a human. |
| Layer 2 review | `workflow.py`, `store.py` | Submitted → Approved → Published; no self-review; only admins publish; only Published is searchable. |
| Retrieval | `retrieval/` | Exact match pinned first (title, title inside a question, source URL), then BM25 (+ optional semantic embedder). Clear "no match" cutoffs. |
| Reliability | `evaluation.py`, `scripts/reliability_gate.py`, `data/golden/` | 50 golden queries + every-article-by-own-title check; fails if any metric drops below the stored baseline. |
| API + UI | `api.py`, `web/index.html` | `/api/search`, `/api/submissions`, review/publish endpoints, feedback; single-file search + submit page. |

## Run it
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[api,dev]"
python -m pytest -q
python scripts/reliability_gate.py
THRIVE_REVIEWER_TOKEN=change-me THRIVE_ADMIN_TOKEN=change-me-too \
  PYTHONPATH=src uvicorn thrive_v2.api:app_factory --factory --port 8000   # open http://localhost:8000
```
Env vars: `THRIVE_REVIEWER_TOKEN`, `THRIVE_ADMIN_TOKEN` (review endpoints are disabled without them), `THRIVE_ALLOWED_ORIGINS` (default `https://dssd-gnv.github.io`), `THRIVE_STORE_PATH` (persist submissions as JSON). Reviewer calls send `Authorization: Bearer <token>` and `X-Actor: <your name>`.

## Reliability results (Dec 2, 2026, Live-sheet snapshot: 456 rows → 451 articles)
| Check | Result |
|---|---|
| Every article found as an exact match by its own title | 451 / 451 |
| Exact-match cases (full title, no "&", inside a sentence, quoted, URL, URL variant) | 6 / 6 at rank 1 |
| Same-title distinct articles both returned as exact | 7 / 7 pairs |
| Existing articles resubmitted unchanged → blocked as duplicate | 384 / 384 |
| Resubmitted with upper-cased title, dropped words, tracking params → blocked | 383 / 384 |
| Genuinely new article falsely blocked | 0 of 1 test article (too few to claim a rate) |
| Validation time against 451 articles | ~17 ms (was 2.75 s) |
| Lexical-only recall@5 on paraphrased questions | 0.76 (19 / 25) |
| Lexical-only correct "no match" | 8 / 9 |

**Known limits.** The 6 paraphrase misses (e.g. "older adults" vs "aging", "overweight" vs "obesity") and the "weather tomorrow" false match are the lexical fallback's ceiling; the semantic embedder is meant to fix them. It could not be downloaded in the build sandbox, so run `python scripts/reliability_gate.py --semantic --update-baseline` on a normal machine and commit that baseline. The golden queries were written by the team and builder from the same sheet, so scores are optimistic until real user questions replace them. Roles use static tokens (prototype only). Persistence is a JSON file.
