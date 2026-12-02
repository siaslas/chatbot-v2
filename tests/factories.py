from thrive_v2.models import Record, Status, Submission
from thrive_v2.normalize import base_id

MAIN = "This report explains how county level data can guide food access programs for older adults in Central Florida."
PROB = "Older adults face food insecurity, transportation barriers, and rising costs of care."
SOL = "Expand delivery programs, fund transportation vouchers, and coordinate with local clinics."
IMPL = "Pilot a delivery partnership with two senior centers and track outcomes each quarter."


def sub(**kw) -> Submission:
    base = dict(
        title="Food Access for Older Adults in Central Florida",
        link="https://drive.google.com/file/d/AAA111/view?usp=sharing",
        authors="Example Institute",
        main_idea=MAIN, problems=PROB, solutions=SOL, implement=IMPL,
        categories=["Healthcare"], submitter="pat@example.org",
    )
    base.update(kw)
    return Submission(**base)


def rec(status=Status.PUBLISHED, **kw) -> Record:
    rid = kw.pop("id", None)
    s = sub(**kw)
    return Record(
        id=rid or base_id(s.title, s.link, s.authors), title=s.title, link=s.link,
        authors=s.authors, main_idea=s.main_idea, problems=s.problems, solutions=s.solutions,
        implement=s.implement, categories=list(s.categories), status=status, submitter=s.submitter,
    )
