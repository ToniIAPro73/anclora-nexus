"""Operator script: synthetic QA profiles and memberships for Anclora Identity regression, QA organization only.

    python -m backend.cli.qa_identity_members [--apply]

Nexus signs people in only when an Identity account has BOTH a local `user_profiles` row (matched by verified e-mail)
and an active `organization_members` row, and the regular invitation flow needs an already signed-in Nexus user, so the
first rows of a QA identity cannot come from the product itself. This script creates exactly those two rows for the
persistent QA identities, with these limits:

* organization: only the isolated production QA organization (scope `isolated-auth-qa`); any other id is refused;
* people: only `tonipmi.test+nexus-a@gmail.com` and `tonipmi.test+nexus-b@gmail.com`, keyed by their Identity subject;
* role: `manager` (never owner/admin); an e-mail that already has a profile elsewhere is refused, never moved or edited;
* it never reads, lists or changes rows of any other organization and prints outcomes only, never secrets.

Dry run by default. It uses the same Neon Data API service path as the backend (NEON_DATA_API_URL and the NEON_JWT_*
settings must be exported by the operator in the shell); no credentials are stored by or in this file.
"""

import argparse
import re
import sys
from datetime import datetime, timezone

QA_ORG_ID = "1a418a27-ca18-4228-bd01-c6fb6b1d9ce8"
QA_SCOPE = "isolated-auth-qa"
QA_ROLE = "manager"
# Identity subject (user id) of each persistent QA identity, from the Identity production registry.
QA_IDENTITIES = {
    "tonipmi.test+nexus-a@gmail.com": ("f3158257-59f1-4c93-a4aa-bce425873f69", "QA Nexus A"),
    "tonipmi.test+nexus-b@gmail.com": ("726d54af-e4bc-4630-9bc6-7ceedcf2ac6a", "QA Nexus B"),
}
EMAIL_PATTERN = re.compile(r"^tonipmi\.test\+nexus-[ab]@gmail\.com$")


def refuse(message: str) -> None:
    print(f"REFUSED: {message}", file=sys.stderr)
    sys.exit(2)


def plan_for(profile_rows: list, member_rows: list, email: str, subject: str) -> dict:
    """Pure decision function (unit-tested): what has to be written for one identity."""
    if profile_rows:
        existing = profile_rows[0]
        if str(existing.get("id")) != subject or str(existing.get("org_id")) != QA_ORG_ID:
            refuse(f"{email} already has a profile outside this QA identity/organization; not touched")
    create_profile = not profile_rows
    active = [m for m in member_rows if str(m.get("org_id")) == QA_ORG_ID and m.get("status") == "active"]
    return {"create_profile": create_profile, "create_membership": not active}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--apply", action="store_true", help="write the rows (default: dry run)")
    args = parser.parse_args()

    for email in QA_IDENTITIES:
        if not EMAIL_PATTERN.match(email):
            refuse(f"{email} is not an allowed QA identity")

    from backend.services.neon_service import neon_service  # imported late: needs the operator's environment

    db = neon_service.client
    org = db.table("organizations").select("id,settings").eq("id", QA_ORG_ID).limit(1).execute().data
    if not org:
        refuse("the QA organization does not exist in this database")
    if QA_SCOPE not in str(org[0]):
        refuse(f"the organization is not marked as scope '{QA_SCOPE}'")

    owners = (
        db.table("organization_members").select("user_id")
        .eq("org_id", QA_ORG_ID).eq("role", "owner").eq("status", "active").limit(1).execute().data
    )
    inviter = owners[0]["user_id"] if owners else None

    for email, (subject, name) in QA_IDENTITIES.items():
        profiles = db.table("user_profiles").select("id,org_id,email").ilike("email", email).limit(1).execute().data
        members = db.table("organization_members").select("org_id,status").eq("user_id", subject).eq("org_id", QA_ORG_ID).execute().data
        plan = plan_for(profiles, members, email, subject)
        print(f"{email}: profile {'create' if plan['create_profile'] else 'exists'}, membership {'create' if plan['create_membership'] else 'exists'}")
        if not args.apply:
            continue
        now = datetime.now(timezone.utc).isoformat()
        if plan["create_profile"]:
            db.table("user_profiles").insert(
                {"id": subject, "org_id": QA_ORG_ID, "email": email, "full_name": name, "role": QA_ROLE}
            ).execute()
        if plan["create_membership"]:
            db.table("organization_members").insert(
                {
                    "org_id": QA_ORG_ID, "user_id": subject, "invited_email": email, "role": QA_ROLE,
                    "status": "active", "invited_by": inviter, "invitation_accepted_at": now,
                    "created_at": now, "updated_at": now,
                }
            ).execute()
        print(f"{email}: applied")
    if not args.apply:
        print("dry run: nothing written (use --apply)")


if __name__ == "__main__":
    main()
