# plan.md — THRIVE Chatbot v2

Status (Dec 2, 2026): **first prototype built** — Layer 1 validation, Layer 2 review workflow + store, exact-match-first retrieval, golden-set gate, FastAPI backend, minimal web UI. Items marked **DECIDE** still need the owner's call.

| Plan item | State |
|---|---|
| Layer 1 checks + duplicate matrix (sections 3) | Built and tested (`validate.py`, `normalize.py`) |
| Layer 2 review, roles, no self-review (section 4) | Built (`workflow.py`, `store.py`); auth is static tokens, needs real SSO |
| Storage (section 5) | In-memory + JSON; Sheet/Airtable adapter not built |
| Exact match first + gate (section 6) | Built; lexical baseline recorded; **semantic baseline not yet recorded** |
| UI (section 7) | Minimal vanilla page in `web/`; React widget not built |
| Hosting / rate limits | Rate limits + CORS built; Cloud Run deploy not done |

## 1. Goals
1. Let anyone submit literature-review entries without letting bad data in.
2. Block entries with missing fields and block duplicates automatically.
3. Add an internal human verification step after the automated checks.
4. Keep retrieval reliable through every change; exact matches always come first.
5. Pick a UI that fits the existing static React site.

Out of scope for now: logins for end users, long chat memory, APA/MLA citations, full-PDF search.

## 2. Submission pipeline

```
Submitter -> [Layer 1: automated checks] -> Submitted/Pending
          -> [Layer 2: internal reviewer] -> Approved -> Published -> (index rebuild)
Failures:  Layer 1 error -> rejected with reasons (nothing stored as pending)
           Reviewer     -> Needs changes (back to submitter) or Rejected
```

Statuses (from the team's Data Notes): Draft -> Submitted -> Needs changes -> Approved -> Published -> Archived.
Roles: **Submitter** (anyone), **Reviewer** (internal), **Admin** (publishes, archives). A reviewer cannot approve their own submission.

**Recommendation on your question: yes, add the internal verification layer.** Automated checks can prove a row is complete and not a copy; they cannot tell whether a summary is accurate, whether the source is credible, whether it belongs in THRIVE, or whether it is spam/plagiarism/a malicious link. Opening submissions to the public raises all of those risks, and one bad entry is served to nonprofit executives as "from the library". Keep the human step lightweight: reviewers see only entries that already passed Layer 1, with the duplicate/similarity findings shown beside the entry, and approve in one click.

## 3. Layer 1: automated checks (blocks the submission)

Required fields for NEW submissions: Title, Link, Authors, MainIdea, Problems, Solutions, THRIVE area(s), Implement.

| Rule | Result |
|---|---|
| Any required field empty or placeholder ("-", "N/A", "TBD", "Unsure") | **Block**, list the missing fields |
| Link not a valid http(s) URL (or Drive/DOI link that can't be canonicalized) | **Block** |
| Summary fields too short to be useful (threshold TBD, e.g. MainIdea < 40 chars) | **Block** |
| THRIVE area not in the allowed list after normalization | **Block** |
| Field over max length / contains markup or instructions aimed at the model | **Block** / sanitize |
| Same canonical source AND near-identical summary (any title) | **Block** as duplicate |
| Same title AND same source AND near-identical summary | **Block** as duplicate |
| Same title, near-identical summary, different source | **Flag** to reviewer (repost/mirror?) |
| Same title, same source, different summary | **Flag** to reviewer (second review of the same paper; may be valid) |
| Same title, different source, different summary | **Pass**, gets its own ID, noted "shared title" |
| Similar (not identical) title to an existing entry | **Flag** to reviewer |

Checks run against Published records AND the pending queue, so two simultaneous submissions can't both slip through.

Notes:
- "Near-identical" = similarity score above a threshold (start ~0.90 on normalized text; tune on the 7 known same-title pairs in the Data Notes tab). Embedding similarity can be added later; start simple and explainable.
- Canonical source: Drive file ID, DOI, or URL with tracking parameters and fragments stripped.
- **DECIDE:** new entries require a Link, but 71 legacy articles have none and the team decided to keep them. Proposal: legacy rows are grandfathered and reported; new submissions must have a link.
- IDs: stable hash of canonical source + normalized title, so same-title/different-source articles never collide (this is the bug class v1 had to fix, and v1 search still maps hits back by title).

## 4. Layer 2: internal review
- Queue shows: the entry, validation findings, any matched existing entries side by side, submitter contact.
- Actions: Approve, Request changes (with comment), Reject (with reason). Two-reviewer rule is optional; **DECIDE** whether first-time submitters need it.
- Target turnaround and who is on the rotation: **DECIDE** (Leila/Eliana/Caitlin/Isha are named in the docs for the current review process).
- Published edits go back through the same pipeline.
- Audit trail: who submitted, who approved, when, what changed.

## 5. Where the data lives
Current source of truth is the Live Google Sheet, which also powers the public site. Options for the staging/published split:
- **A (lightest):** keep the Sheet; add a Status column plus protected columns and dropdowns; a small backend validates and writes to a separate Submissions tab; reviewers promote rows. Lowest change, but the public site would need to read only Published rows.
- **B:** structured form feeding Airtable/Retool/a database; stronger validation and IDs, more infrastructure.
- **C:** Git-managed CSV/JSON via pull requests; best history, poor for non-technical reviewers.
Recommendation: A first, behind a storage interface so B can replace it. **DECIDE** the source of truth (Docs disagree: Decisions tab says Live, Project Plan still says Master).

## 6. Retrieval reliability (applies to every change)
- **Exact match first:** exact normalized title, full title contained in the query, or the article's source URL -> show that entry first, labeled "Exact match"; all entries sharing the title are shown. Then hybrid (semantic + keyword) results below, without repeating it.
- **Golden set** (`data/golden/`): queries with expected articles, including exact-title queries, paraphrases, shared-title cases, no-match cases, injection/nonsense input, multi-topic queries. Seed from the team's Test Questions tab (3 per article: Topic/Problem/Action) and v1's 18 questions; replace with real user questions as they arrive.
- **Metrics:** recall@5, precision@5, MRR, exact-match@1, correct no-match rate (count a "loosely related" warning separately, not as a pass).
- **Gate:** CI fails if any metric drops below the stored baseline. A deliberate drop needs owner approval. Re-run on every change touching data, index, search, thresholds, or prompts, and when new articles are published (spot check new entries are findable by their own titles).
- After publishing, an automatic check: each new article must be retrievable by its own title and by one of its test questions.
- Known v1 issues to fix in v2 before building on it: title-based hit lookup with duplicate titles; evaluation counts low-confidence as a pass; off-topic queries return loosely related results.

## 7. UI recommendation
Streamlit was fine for the prototype but is a weak fit for the public product: it reruns the whole script on each interaction, embeds into a static GitHub Pages site only via an iframe, is hard to brand, and ties UI to one Python process per session.

**Recommended:** a React + TypeScript chat widget inside the existing DSSD site (React/Vite/Tailwind), calling a FastAPI backend on Cloud Run (CORS limited to the site origin, API key server-side, rate limits). Layout:
- Search/chat box with 3-4 starter questions and area filter chips.
- Exact match shown as a pinned card at the top ("Exact match").
- Result cards: title (link), areas, authors, "why it matched", expandable summary, thumbs up/down, "link unavailable" label when needed.
- Clear empty state ("I couldn't find that in the library") plus related articles.
- A public "Submit an article" form using the same validation rules, showing field-level errors.
- Reviewer queue: separate internal page (Streamlit or Retool is fine here since it is internal and low traffic).

Quick alternatives if a faster demo is needed: **Chainlit** (chat-native, Python) or **Gradio**. Both still need an iframe on the static site, so treat them as demo tools. **DECIDE:** button/panel on the library site vs separate page (open question in the docs).

## 8. Milestones (no code until approved)
1. Approve this plan and resolve the DECIDE items.
2. Write the spec for validation rules + duplicate thresholds; build a labeled duplicate test set from the known same-title pairs.
3. Build the golden set and record the v1 baseline (this is the bar v2 must not drop below).
4. Implement validation + status workflow + staging, with tests.
5. Implement exact-match-first and fix the title-lookup bug, passing the gate.
6. FastAPI backend, then React widget and submission form.
7. Reviewer queue, hosting, rate limits, user testing with nonprofit staff.

## 9. Open questions
- Source of truth: Live vs Master (Master has ~250 more rows than published).
- Who owns the AI key/billing; which model (Gemini vs others; v1 supports Anthropic/OpenAI only).
- Are submitters identified (email) or anonymous? Spam/abuse controls and privacy/disclaimer for logging.
- Do legacy rows with missing fields get backfilled? Who owns that?
- Reviewer capacity and turnaround for an open submission queue.
