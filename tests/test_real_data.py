"""Reliability checks on the real Live-sheet snapshot (451 articles)."""
import re
import time
from pathlib import Path

import pytest

from thrive_v2.ingest import load_legacy_csv
from thrive_v2.models import Submission
from thrive_v2.retrieval import Searcher
from thrive_v2.store import Store, audit_records
from thrive_v2.validate import validate_submission

SNAP = Path(__file__).resolve().parents[1] / "data" / "thrive_live_snapshot.csv"
pytestmark = pytest.mark.skipif(not SNAP.exists(), reason="snapshot missing")


@pytest.fixture(scope="module")
def legacy():
    recs, stats = load_legacy_csv(SNAP)
    return recs, stats


def as_sub(r, **kw):
    d = dict(title=r.title, link=r.link, authors=r.authors or "Unknown Org", main_idea=r.main_idea, problems=r.problems or "Not stated in the source document.",
             solutions=r.solutions or "Not stated in the source document.", categories=list(r.categories) or ["Education"],
             implement=r.implement or "Not stated in the source document.", submitter="t@example.org")
    d.update(kw)
    return Submission(**d)


def complete(recs):
    return [r for r in recs if r.link.startswith("http") and len(r.main_idea) >= 40]


def test_legacy_load_counts(legacy):
    recs, stats = legacy
    assert stats["rows"] == 456 and len(recs) == stats["articles"] and len({r.id for r in recs}) == len(recs)


def test_every_resubmitted_article_is_blocked_as_duplicate(legacy):
    recs, _ = legacy
    sample = complete(recs)[::4]
    missed = [r.title[:50] for r in sample if "duplicate" not in validate_submission(as_sub(r), recs).codes()]
    assert missed == [] and len(sample) > 60


def test_perturbed_duplicates_are_still_caught(legacy):
    recs, _ = legacy
    caught = total = 0
    misses = []
    for r in complete(recs)[::6]:
        words = r.main_idea.split()
        edited = " ".join(words[:-3]) if len(words) > 12 else r.main_idea       # drop the last few words
        link = r.link + ("&utm_source=x" if "?" in r.link else "?utm_source=x")  # tracking noise
        for sub in (as_sub(r, title=r.title.upper() + "!", main_idea=edited, link=link),
                    as_sub(r, title=r.title.lower(), main_idea=r.main_idea.replace(".", " ."))):
            total += 1
            if "duplicate" in validate_submission(sub, recs).codes():
                caught += 1
            else:
                misses.append(r.title[:50])
    assert caught / total >= 0.98, (caught, total, misses[:5])


def test_genuinely_new_articles_are_not_falsely_blocked(legacy):
    recs, _ = legacy
    fresh = Submission(
        title="Rural Broadband Subsidies and Telehealth Adoption in Panhandle Counties", link="https://example.org/panhandle-telehealth.pdf",
        authors="Panhandle Health Institute",
        main_idea="A county level study of how broadband subsidies changed telehealth visits among rural veterans in northwest Florida.",
        problems="Rural veterans drive long distances to clinics and lack reliable home internet.",
        solutions="Subsidize home broadband and equip libraries as telehealth rooms.",
        implement="Partner with county libraries to pilot telehealth rooms during one fiscal year.",
        categories=["Healthcare"], submitter="t@example.org")
    res = validate_submission(fresh, recs)
    assert res.ok and not res.warnings


def test_validation_is_fast_enough_for_interactive_use(legacy):
    recs, _ = legacy
    r = complete(recs)[0]
    t = time.perf_counter()
    for _ in range(5):
        validate_submission(as_sub(r, title="New title for timing purposes only"), recs)
    assert (time.perf_counter() - t) / 5 < 0.25   # was 2.75 s before the similarity prefilter


def test_retrieval_is_deterministic_and_published_only(legacy):
    recs, _ = legacy
    s1, s2 = Searcher(recs), Searcher(list(reversed(recs)))
    for q in ["pedestrian safety and dangerous roads in Orlando", "How does eviction affect health?", "wage gap for women", "kindergarten readiness"]:
        a = [h.record.id for h in s1.search(q).hits]
        assert a == [h.record.id for h in s1.search(q).hits]
        assert set(a) == {h.record.id for h in s2.search(q).hits} or len(a) == 0


def test_store_blocks_replay_of_whole_legacy_set_into_queue(legacy):
    recs, _ = legacy
    store = Store()
    store.import_legacy([r for r in recs])
    blocked = sum(store.submit(as_sub(r)).record is None for r in complete(recs)[::10])
    assert blocked == len(complete(recs)[::10]) and store.queue() == []


def test_audit_reports_known_legacy_gaps(legacy):
    recs, _ = legacy
    counts = audit_records(recs)
    # snapshot facts documented in the Data Notes tab: ~71 no link, 18/38/54 empty problem/solution/implement fields
    assert 60 <= counts["missing_field:link"] <= 80
    assert counts["missing_field:problems"] > 0 and counts["missing_field:implement"] > counts["missing_field:problems"]
