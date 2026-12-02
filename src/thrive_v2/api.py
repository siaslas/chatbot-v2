"""FastAPI backend: search, public submissions (Layer 1), and reviewer/admin actions (Layer 2).

Prototype notes: roles come from static bearer tokens (THRIVE_REVIEWER_TOKEN / THRIVE_ADMIN_TOKEN)
and an X-Actor header; replace with real SSO before production. Keys and tokens stay server-side.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .ingest import load_legacy_csv
from .models import Record, Submission
from .normalize import CATEGORIES
from .retrieval import Searcher
from .store import Store
from .workflow import Role, WorkflowError

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SNAPSHOT = ROOT / "data" / "thrive_live_snapshot.csv"
DEFAULT_LIMITS = {"search": (120, 60), "submit": (10, 3600), "feedback": (60, 60)}  # (calls, seconds)


class SubmissionIn(BaseModel):
    title: str = Field("", max_length=400)
    link: str = Field("", max_length=2100)
    authors: str = Field("", max_length=600)
    main_idea: str = Field("", max_length=4500)
    problems: str = Field("", max_length=4500)
    solutions: str = Field("", max_length=4500)
    implement: str = Field("", max_length=4500)
    categories: list[str] = Field(default_factory=list, max_length=12)
    submitter: str = Field("", max_length=200)


class ReviewIn(BaseModel):
    action: str
    note: str = Field("", max_length=1000)


class FeedbackIn(BaseModel):
    query: str = Field(max_length=300)
    article_id: str = Field(max_length=80)
    rating: str


class RateLimiter:
    def __init__(self, limits: dict[str, tuple[int, int]]):
        self.limits, self.hits, self.lock = limits, defaultdict(deque), threading.Lock()

    def check(self, bucket: str, key: str) -> None:
        calls, window = self.limits[bucket]
        now = time.monotonic()
        with self.lock:
            q = self.hits[(bucket, key)]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= calls:
                raise HTTPException(429, "Too many requests. Please try again shortly.")
            q.append(now)


def _hit_json(h) -> dict:
    r = h.record
    return {
        "id": r.id, "title": r.title, "link": r.link, "authors": r.authors, "categories": r.categories,
        "kind": h.kind, "exact": h.exact, "matched_field": h.matched_field, "snippet": h.snippet,
        "via": h.via, "main_idea": r.main_idea, "problems": r.problems, "solutions": r.solutions,
        "implement": r.implement,
    }


def _finding_json(f) -> dict:
    return {"code": f.code, "severity": f.severity.value, "message": f.message, "field": f.field, "matches": list(f.matches)}


def create_app(
    store: Store | None = None,
    tokens: dict[str, Role] | None = None,
    limits: dict[str, tuple[int, int]] | None = None,
    allowed_origins: list[str] | None = None,
    embedder=None,
    feedback_path: str | Path | None = None,
    store_path: str | Path | None = None,
    snapshot: str | Path | None = DEFAULT_SNAPSHOT,
) -> FastAPI:
    if tokens is None:
        tokens = {t: r for t, r in ((os.getenv("THRIVE_REVIEWER_TOKEN"), Role.REVIEWER), (os.getenv("THRIVE_ADMIN_TOKEN"), Role.ADMIN)) if t}
    store_path = store_path or os.getenv("THRIVE_STORE_PATH")
    if store is None:
        if store_path and Path(store_path).exists():
            store = Store.load(store_path)
        else:
            store = Store()
            if snapshot and Path(snapshot).exists():
                store.import_legacy(load_legacy_csv(snapshot)[0])
    origins = allowed_origins if allowed_origins is not None else \
        os.getenv("THRIVE_ALLOWED_ORIGINS", "https://dssd-gnv.github.io").split(",")

    app = FastAPI(title="THRIVE Library Chatbot v2", version="0.0.1")
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in origins if o.strip()],
                       allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type", "X-Actor"])
    limiter = RateLimiter({**DEFAULT_LIMITS, **(limits or {})})
    state = {"searcher": None}
    lock = threading.RLock()

    def searcher() -> Searcher:
        with lock:
            if state["searcher"] is None:
                state["searcher"] = Searcher.from_store(store, embedder)
            return state["searcher"]

    def invalidate() -> None:
        with lock:
            state["searcher"] = None
            if store_path:
                store.save(store_path)

    def client_key(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def require(*roles: Role):
        def dep(authorization: str | None = Header(None), x_actor: str | None = Header(None)):
            if not tokens:
                raise HTTPException(503, "Review endpoints are disabled: no tokens configured.")
            token = (authorization or "").removeprefix("Bearer ").strip()
            role = next((r for t, r in tokens.items() if hmac.compare_digest(t, token)), None)
            if role is None:
                raise HTTPException(401, "Missing or invalid token.")
            if role not in roles and role is not Role.ADMIN:
                raise HTTPException(403, "Not allowed for this role.")
            if not x_actor or not x_actor.strip():
                raise HTTPException(400, "X-Actor header (your name) is required.")
            return role, x_actor.strip()
        return dep

    @app.get("/health")
    def health():
        return {"ok": True, "published": len(store.published()), "queued": len(store.queue())}

    @app.get("/api/areas")
    def areas():
        return {"areas": list(CATEGORIES)}

    @app.get("/api/search")
    def search(request: Request, q: str = "", area: list[str] | None = None, k: int = 5):
        limiter.check("search", client_key(request))
        res = searcher().search(q[:300], areas=area or None, k=max(1, min(k, 10)))
        return {"status": res.status, "message": res.message, "low_confidence": res.low_confidence,
                "hits": [_hit_json(h) for h in res.hits]}

    @app.post("/api/submissions", status_code=201)
    def submit(request: Request, body: SubmissionIn):
        limiter.check("submit", client_key(request))
        out = store.submit(Submission(**body.model_dump()))
        if out.record is None:
            raise HTTPException(422, {"blocked": True, "findings": [_finding_json(f) for f in out.result.findings]})
        invalidate()
        return {"id": out.record.id, "status": out.record.status.value,
                "findings": [_finding_json(f) for f in out.result.findings]}

    @app.get("/api/review/queue")
    def queue(auth=Depends(require(Role.REVIEWER))):
        return {"queue": [
            {"id": r.id, "title": r.title, "link": r.link, "submitter": r.submitter, "categories": r.categories,
             "main_idea": r.main_idea, "problems": r.problems, "solutions": r.solutions, "implement": r.implement,
             "findings": [_finding_json(f) for f in store.findings.get(r.id, [])]}
            for r in store.queue()]}

    @app.post("/api/review/{rid}")
    def review(rid: str, body: ReviewIn, auth=Depends(require(Role.REVIEWER))):
        role, actor = auth
        try:
            rec = store.review(rid, body.action, actor, role, body.note)
        except WorkflowError as e:
            raise HTTPException(403 if "own submission" in str(e) or "cannot" in str(e) else 409, str(e)) from None
        invalidate()
        return {"id": rec.id, "status": rec.status.value}

    @app.post("/api/admin/publish/{rid}")
    def publish(rid: str, auth=Depends(require(Role.ADMIN))):
        role, actor = auth
        try:
            rec = store.publish(rid, actor, role)
        except WorkflowError as e:
            raise HTTPException(409, str(e)) from None
        invalidate()
        return {"id": rec.id, "status": rec.status.value}

    @app.post("/api/feedback", status_code=204)
    def feedback(request: Request, body: FeedbackIn):
        limiter.check("feedback", client_key(request))
        if body.rating not in ("up", "down") or body.article_id not in store.records:
            raise HTTPException(422, "Invalid feedback.")
        if feedback_path:
            with open(feedback_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.time(), "query": body.query, "article": body.article_id, "rating": body.rating}) + "\n")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(ROOT / "web" / "index.html", media_type="text/html")

    app.state.store = store
    return app


def app_factory() -> FastAPI:  # uvicorn thrive_v2.api:app_factory --factory
    return create_app()
