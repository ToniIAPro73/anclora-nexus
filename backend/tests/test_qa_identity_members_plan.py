import pytest

from backend.cli import qa_identity_members as q

SUBJECT = "f3158257-59f1-4c93-a4aa-bce425873f69"
EMAIL = "tonipmi.test+nexus-a@gmail.com"


def test_creates_both_rows_for_a_new_qa_identity():
    assert q.plan_for([], [], EMAIL, SUBJECT) == {"create_profile": True, "create_membership": True}


def test_is_idempotent_when_rows_already_exist():
    profile = [{"id": SUBJECT, "org_id": q.QA_ORG_ID, "email": EMAIL}]
    member = [{"org_id": q.QA_ORG_ID, "status": "active"}]
    assert q.plan_for(profile, member, EMAIL, SUBJECT) == {"create_profile": False, "create_membership": False}


def test_never_touches_a_profile_that_belongs_elsewhere():
    with pytest.raises(SystemExit):
        q.plan_for([{"id": "someone-else", "org_id": "other-org", "email": EMAIL}], [], EMAIL, SUBJECT)


def test_only_synthetic_nexus_qa_emails_are_allowed():
    assert all(q.EMAIL_PATTERN.match(e) for e in q.QA_IDENTITIES)
    assert not q.EMAIL_PATTERN.match("toni.ballesteros.73@gmail.com")
