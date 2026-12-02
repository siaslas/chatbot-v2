import pytest

from tests.factories import rec, sub
from thrive_v2.models import Status
from thrive_v2.store import Store, audit_records
from thrive_v2.workflow import Role, WorkflowError, transition


def test_blocked_submission_is_not_stored():
    s = Store()
    out = s.submit(sub(authors=""))
    assert out.record is None and not out.result.ok and s.records == {}


def test_happy_path_submit_review_publish_then_visible_to_retrieval():
    s = Store()
    out = s.submit(sub(submitter="pat"))
    rid = out.record.id
    assert out.record.status is Status.SUBMITTED and s.published() == []
    assert [r.id for r in s.queue()] == [rid]
    s.review(rid, "approve", "lee", Role.REVIEWER)
    assert s.published() == []                       # approved is still not searchable
    s.publish(rid, "admin1")
    assert [r.id for r in s.published()] == [rid]
    assert any("published" in h for h in s.get(rid).history)


def test_concurrent_duplicate_in_pending_queue_is_blocked():
    s = Store()
    assert s.submit(sub()).record is not None
    again = s.submit(sub())
    assert again.record is None and "duplicate" in again.result.codes()


def test_same_title_distinct_articles_get_distinct_ids():
    s = Store()
    first = s.submit(sub()).record
    second = s.submit(sub(link="https://example.org/x.pdf",
                          main_idea="An unrelated study about school meal programs and attendance in Orange County schools.",
                          problems="Students miss class when meals are unreliable.", solutions="Offer free breakfast at every school.")).record
    assert second is not None and first.id != second.id and first.title == second.title


def test_same_base_id_gets_suffix_when_second_review_allowed():
    s = Store()
    a = s.submit(sub()).record
    b = s.submit(sub(main_idea="A different review of the same paper that concentrates on housing vouchers and evictions policy.",
                     problems="Evictions rise when rent outpaces wages.", solutions="Fund emergency rental assistance and legal aid.")).record
    assert b is not None and b.id == f"{a.id}-2"
    assert "second_review_same_source" in {f.code for f in s.findings[b.id]}


def test_no_self_review_and_role_limits():
    s = Store()
    rid = s.submit(sub(submitter="pat")).record.id
    with pytest.raises(WorkflowError):
        s.review(rid, "approve", "pat", Role.REVIEWER)
    with pytest.raises(WorkflowError):
        s.review(rid, "approve", "pat", Role.ADMIN)
    with pytest.raises(WorkflowError):
        s.review(rid, "approve", "someone", Role.SUBMITTER)
    s.review(rid, "approve", "lee", Role.REVIEWER)
    with pytest.raises(WorkflowError):
        s.publish(rid, "lee", Role.REVIEWER)         # only admins publish


def test_cannot_skip_review_or_publish_unreviewed():
    s = Store()
    rid = s.submit(sub()).record.id
    with pytest.raises(WorkflowError):
        s.publish(rid, "admin1")                     # submitted -> published is not allowed
    r = rec(status=Status.APPROVED)
    with pytest.raises(WorkflowError):
        transition(r, Status.PUBLISHED, "admin1", Role.ADMIN)   # approved but never reviewed


def test_needs_changes_loop_revalidates_and_only_owner_resubmits():
    s = Store()
    rid = s.submit(sub(submitter="pat")).record.id
    s.review(rid, "request_changes", "lee", Role.REVIEWER, "add detail")
    with pytest.raises(WorkflowError):
        s.resubmit(rid, sub(submitter="pat"), "intruder")
    bad = s.resubmit(rid, sub(authors="", submitter="pat"), "pat")
    assert bad.record is None and s.get(rid).status is Status.NEEDS_CHANGES
    good = s.resubmit(rid, sub(authors="Revised Authors", submitter="pat"), "pat")
    assert good.record.status is Status.SUBMITTED and good.record.authors == "Revised Authors"


def test_rejected_entries_never_published_and_can_be_resubmitted_as_new():
    s = Store()
    rid = s.submit(sub(submitter="pat")).record.id
    s.review(rid, "reject", "lee", Role.REVIEWER, "spam")
    assert s.published() == []
    assert s.submit(sub(submitter="pat")).record is not None   # rejected records don't block a corrected resubmission


def test_legacy_import_is_grandfathered_and_audited():
    s = Store()
    old = rec(id="legacy1", link="", problems="")
    s.import_legacy([old])
    assert [r.id for r in s.published()] == ["legacy1"]
    counts = audit_records(s.published())
    assert counts["missing_field:link"] == 1 and counts["missing_field:problems"] == 1


def test_save_and_load_roundtrip(tmp_path):
    s = Store()
    rid = s.submit(sub(submitter="pat")).record.id
    s.review(rid, "approve", "lee", Role.REVIEWER)
    p = tmp_path / "store.json"
    s.save(p)
    s2 = Store.load(p)
    assert s2.get(rid).status is Status.APPROVED and s2.get(rid).reviewer == "lee"
