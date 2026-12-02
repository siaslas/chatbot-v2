import pytest
from fastapi.testclient import TestClient

from tests.factories import rec, sub
from thrive_v2.api import create_app
from thrive_v2.store import Store
from thrive_v2.workflow import Role

REV, ADM = "rev-token", "adm-token"


def body(**kw):
    s = sub(**kw)
    return {"title": s.title, "link": s.link, "authors": s.authors, "main_idea": s.main_idea, "problems": s.problems,
            "solutions": s.solutions, "implement": s.implement, "categories": s.categories, "submitter": s.submitter}


@pytest.fixture
def client(tmp_path):
    store = Store()
    store.import_legacy([rec(id="seed1", title="Eviction & Health: A Vicious Cycle",
                             link="https://ex.org/e.pdf", main_idea="Evictions are linked to worse health, stress and housing instability for families.")])
    app = create_app(store=store, tokens={REV: Role.REVIEWER, ADM: Role.ADMIN}, snapshot=None,
                     feedback_path=tmp_path / "fb.jsonl", allowed_origins=["https://dssd-gnv.github.io"],
                     limits={"submit": (4, 3600)})
    return TestClient(app)


def auth(token, actor):
    return {"Authorization": f"Bearer {token}", "X-Actor": actor}


def test_search_returns_exact_match_pinned_first(client):
    d = client.get("/api/search", params={"q": "eviction health a vicious cycle"}).json()
    assert d["status"] == "ok" and d["hits"][0]["exact"] and d["hits"][0]["id"] == "seed1"


def test_search_validation_and_no_match(client):
    assert client.get("/api/search", params={"q": "best pizza in orlando"}).json()["status"] == "no_match"
    assert client.get("/api/search", params={"q": ""}).json()["status"] == "empty"


def test_blocked_submission_returns_field_errors_and_is_not_queued(client):
    r = client.post("/api/submissions", json=body(authors="", link="not a url"))
    assert r.status_code == 422
    codes = {(f["code"], f["field"]) for f in r.json()["detail"]["findings"]}
    assert ("missing_field", "authors") in codes and ("invalid_link", "link") in codes
    assert client.get("/health").json()["queued"] == 0


def test_duplicate_of_published_is_blocked(client):
    dup = body(title="Eviction & Health: A Vicious Cycle", link="https://ex.org/e.pdf",
               main_idea="Evictions are linked to worse health, stress and housing instability for families.",
               problems="x" * 30, solutions="y" * 30, implement="z" * 30)
    # same source + same main idea -> blocked even though other fields differ
    r = client.post("/api/submissions", json=dup)
    assert r.status_code == 422 and any(f["code"] == "duplicate" for f in r.json()["detail"]["findings"])


def test_full_flow_pending_not_searchable_until_reviewed_and_published(client):
    new = body(title="Zoning Reform and Housing Supply in Florida Cities", link="https://ex.org/z.pdf",
               main_idea="Zoning reform can increase housing supply and lower rents in fast growing Florida cities.",
               problems="Restrictive zoning limits new homes and raises rents.", solutions="Allow duplexes and reduce parking minimums.",
               implement="Draft a model ordinance with city planners and test it in one district.", submitter="pat")
    r = client.post("/api/submissions", json=new)
    assert r.status_code == 201
    rid = r.json()["id"]
    assert client.get("/api/search", params={"q": "Zoning Reform and Housing Supply in Florida Cities"}).json()["status"] == "no_match"

    assert client.get("/api/review/queue").status_code == 401
    q = client.get("/api/review/queue", headers=auth(REV, "lee")).json()["queue"]
    assert [x["id"] for x in q] == [rid]

    assert client.post(f"/api/review/{rid}", json={"action": "approve"}, headers=auth(REV, "pat")).status_code == 403  # own submission
    assert client.post(f"/api/review/{rid}", json={"action": "approve"}, headers=auth(REV, "lee")).status_code == 200
    assert client.post(f"/api/admin/publish/{rid}", headers=auth(REV, "lee")).status_code == 403   # reviewers cannot publish
    assert client.get("/api/search", params={"q": "Zoning Reform and Housing Supply in Florida Cities"}).json()["status"] == "no_match"
    assert client.post(f"/api/admin/publish/{rid}", headers=auth(ADM, "root")).status_code == 200
    hit = client.get("/api/search", params={"q": "Zoning Reform and Housing Supply in Florida Cities"}).json()["hits"][0]
    assert hit["id"] == rid and hit["exact"]


def test_auth_rules(client):
    assert client.get("/api/review/queue", headers=auth("wrong", "x")).status_code == 401
    assert client.get("/api/review/queue", headers={"Authorization": f"Bearer {REV}"}).status_code == 400  # missing X-Actor


def test_review_endpoints_disabled_without_tokens():
    app = create_app(store=Store(), tokens={}, snapshot=None)
    assert TestClient(app).get("/api/review/queue", headers=auth("a", "b")).status_code == 503


def test_submission_rate_limit(client):
    codes = [client.post("/api/submissions", json=body(authors="")).status_code for _ in range(6)]
    assert codes[:4] == [422] * 4 and codes[4:] == [429, 429]


def test_cors_allows_only_configured_origin(client):
    ok = client.get("/api/areas", headers={"Origin": "https://dssd-gnv.github.io"})
    bad = client.get("/api/areas", headers={"Origin": "https://evil.example"})
    assert ok.headers.get("access-control-allow-origin") == "https://dssd-gnv.github.io"
    assert "access-control-allow-origin" not in bad.headers


def test_feedback_and_ui_page(client, tmp_path):
    assert client.post("/api/feedback", json={"query": "q", "article_id": "seed1", "rating": "up"}).status_code == 204
    assert client.post("/api/feedback", json={"query": "q", "article_id": "nope", "rating": "up"}).status_code == 422
    assert (tmp_path / "fb.jsonl").read_text().count("seed1") == 1
    page = client.get("/")
    assert page.status_code == 200 and "THRIVE Library Guide" in page.text
    assert "innerHTML" not in page.text            # UI builds DOM with textContent only (no HTML injection)
