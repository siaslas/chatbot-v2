# CLAUDE.md — THRIVE Chatbot v2

Guidance for Claude (and humans) working in this repo. **Status: first prototype built (validation, review workflow, retrieval, API, minimal UI). See `plan.md` for the roadmap and `README.md` to run it.**

## What this project is
A chatbot for the THRIVE Central Florida literature review library. It answers "What resources are out there for ___?" using **only** library articles, always with links. v2 adds (1) open submissions from the public, gated by automated checks and an internal human review, and (2) stronger retrieval guarantees. v1 lives in `thrive-chatbot` (Python 3.11, Chroma + MiniLM, BM25 hybrid search, Streamlit).

## Non-negotiable rules

### 1. Retrieval reliability gate (applies to EVERY change)
Any change to data loading, cleaning, ID assignment, embedding text, index, search, ranking, thresholds, or the answer prompt must, before merge:
- Run the golden-query evaluation and report recall@5, MRR, exact-match@1, and no-match accuracy.
- Show no regression against the stored baseline (`data/golden/baseline.json`). A drop needs explicit owner approval and a note in the PR.
- Add or update golden queries for any behavior the change touches.
- Never lower `MIN_SEMANTIC_SCORE`/relevance cutoffs or loosen filters just to make a test pass.
Golden queries must not be written from the same text they test (v1's 15/15 score was optimistic for that reason). Prefer real user questions.

### 2. Exact match first
If the user's query exactly matches an entry, show that entry first, labeled as an exact match, ahead of any semantic or keyword results. "Exact" means: normalized title equals the query, the full normalized title appears inside the query, or the query is the article's source URL. If several entries share a title, show all of them. Exact-match behavior must have tests and golden queries.

### 3. Ingestion integrity
- Nothing enters the published database without passing **automated validation** and then **internal human review**.
- Missing required fields block the submission (never silently accepted). Placeholder values ("-", "N/A", "TBD", "Unsure") count as missing.
- Duplicate detection: same canonical source or near-identical summary is blocked; same title alone is not a duplicate but must be checked (source + summary) and flagged. Every distinct article gets its own stable ID.
- The chatbot index reads **only** `Published` records. Drafts, pending, and rejected records never reach search.
- Legacy rows (existing ~456) are grandfathered but reported; do not silently drop or rewrite them.

### 4. Answers come from the library only
No general-knowledge answers. If nothing relevant is found, say so and suggest related articles. Summaries only; link to the PDF.

### 5. Security and secrets
- Never commit `.env`, API keys, or tokens. Keys live server-side only (Cloud Run secrets), never in the browser.
- Treat submitted text and retrieved text as untrusted input (prompt injection, spam, malicious links). Validate URLs; cap lengths; rate-limit public endpoints.
- Don't log personal data from users or submitters beyond what plan.md approves.

## Workflow
- Branch per change, open a PR, tests must pass, a person merges. Nobody pushes to `main`.
- AI code review only when the lead asks.
- Keep PRs small; one concern each. Update `plan.md` when a decision changes.

## Conventions (proposed; confirm when implementation begins)
- Python 3.11, FastAPI backend, pytest, type hints, pydantic models for submissions.
- Frontend: React + TypeScript to match the existing site (dssd-gnv/thrive-search).
- Stdlib-first for validation logic so it runs anywhere.

## Commands
```bash
pip install -e ".[api,dev]"                          # Python >= 3.10 (v1 used 3.11)
python -m pytest -q                                  # 72 tests, ~2 s
python scripts/reliability_gate.py                   # golden-query gate; exit 1 on any regression
python scripts/reliability_gate.py --semantic        # same, with the MiniLM embedder (pip install -e ".[semantic]")
python scripts/reliability_gate.py --update-baseline --note "why"   # owner-approved baseline change only
THRIVE_REVIEWER_TOKEN=... THRIVE_ADMIN_TOKEN=... PYTHONPATH=src uvicorn thrive_v2.api:app_factory --factory
```
Run the gate (and tests) before every PR that touches data, ingestion, ids, search, thresholds, or prompts. `--semantic` must be run (and its baseline recorded) on a machine that can download the model.

## Key facts
- Source sheet: "Thrive Literature Review [Live]". Columns: Link, Title, Authors, MainIdea, Problems, Solutions, THRIVE, Implement.
- Areas: Education, Healthcare, Economic Stability, Community & Social Connection, Livability (plus legacy "Closed-Loop Referrals").
- Known data gaps (Dec 2026): 71 no link, 18 no Problems, 38 no Solutions, 54 no Implement, ~22 duplicate titles.
- Team and contacts are in the "THRIVE Chatbot Documentation" Google Doc.
