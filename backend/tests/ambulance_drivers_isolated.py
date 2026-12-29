import os
import sys

from pathlib import Path
from datetime import timedelta

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emergency_isolation import isolated
from fastapi import FastAPI
from fastapi.testclient import TestClient

with isolated(mysql=False) as factory:

    from app.routers import ambulance_drivers
    from app.models import (
        Hospital,
        User,
        Ambulance,
        HospitalDriverMembership as Membership,
        AmbulanceDriverInvitation as Invitation,
        AmbulanceDriverAssignment as Assignment,
    )

    from app.utils.security import create_access_token
    from app.models.ambulance import utc_now

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1"

    app = FastAPI()
    app.include_router(ambulance_drivers.router)

    client = TestClient(app)
    passed = []

    with factory() as db:

        for i in range(1, 3):

            db.add(Hospital(
                id=i,
                name=f"Test Hospital {i}",
                email=f"h{i}@example.org",
                phone_number="0000000000",
                password_hash="test-only",
                address="Isolated",
                is_active=True,
            ))

        for i in range(1, 4):

            db.add(User(
                id=i,
                full_name=f"Test User {i}",
                email=f"u{i}@example.org",
                phone_number=f"000000000{i}",
                password_hash="test-only",
                is_active=True,
            ))

        db.commit()

    def token(role, number):

        prefix = "h" if role == "hospital" else "u"

        return create_access_token({
            "sub": f"{prefix}{number}@example.org",
            "role": role,
        })

    h1 = token("hospital", 1)
    h2 = token("hospital", 2)

    u1 = token("user", 1)
    u2 = token("user", 2)
    u3 = token("user", 3)

    hospital_path = "/api/hospitals/drivers"
    user_path = "/api/users/driver"

    def request(method, path, auth=None, body=None):

        return client.request(
            method,
            path,
            headers={
                "Authorization": "Bearer " + auth
            } if auth else {},
            json=body,
        )

    def check(label, condition):

        assert condition, label
        passed.append(label)
        print("PASS:", label)

    def data(response):
        return response.json()["data"]

    def invite(email, auth=h1):
        return request(
            "POST",
            hospital_path + "/invite",
            auth,
            {"email": email},
        )

    def respond(iid, auth, action="accept"):
        return request(
            "POST",
            user_path + f"/invitations/{iid}/{action}",
            auth,
        )

    def memberships(auth):
        return data(request(
            "GET",
            user_path + "/memberships",
            auth,
        ))

    def revoke(mid, auth=h1):
        return request(
            "POST",
            hospital_path + f"/{mid}/revoke",
            auth,
        )

    check(
        "Unauthenticated invite blocked",
        invite("u1@example.org", None).status_code == 401
    )

    check(
        "Normal user cannot invite drivers",
        invite("u1@example.org", u1).status_code == 401
    )

    check(
        "Unverified hospital blocked",
        invite("u1@example.org", h2).status_code == 403
    )

    check(
        "Unknown user blocked",
        invite("unknown@example.org").status_code == 404
    )

    check(
        "Invalid email rejected",
        invite("invalid-email").status_code == 422
    )

    check(
        "User has no initial authorization",
        memberships(u1) == []
    )

    response = invite("u1@example.org")

    check(
        "Invitation created",
        response.status_code == 201
    )

    first = data(response)
    iid = first["id"]
    mid = first["membership_id"]

    check(
        "Invitation initially pending",
        first["status"] == "PENDING"
    )

    check(
        "Pending membership not authorized",
        memberships(u1)[0]["driver_authorized"] is False
    )

    check(
        "Duplicate invitation blocked",
        invite("u1@example.org").status_code == 409
    )

    check(
        "Other user cannot see invitation",
        data(request(
            "GET",
            user_path + "/invitations",
            u2
        )) == []
    )

    check(
        "Cross-account acceptance blocked",
        respond(iid, u2).status_code == 404
    )

    check(
        "Hospital cannot accept as driver",
        respond(iid, h1).status_code == 401
    )

    response = respond(iid, u1)

    check(
        "Driver invitation accepted",
        response.status_code == 200
        and data(response)["status"] == "ACCEPTED"
    )

    check(
        "Driver authorization enabled",
        memberships(u1)[0]["driver_authorized"] is True
    )

    check(
        "Driver initially off duty",
        memberships(u1)[0]["duty_status"] == "OFF_DUTY"
    )

    check(
        "Repeated acceptance safe",
        respond(iid, u1).status_code == 200
    )

    check(
        "Accepted invitation cannot be rejected",
        respond(iid, u1, "reject").status_code == 409
    )

    check(
        "Authorized driver cannot be reinvited",
        invite("u1@example.org").status_code == 409
    )

    check(
        "Other hospital driver list isolated",
        data(request(
            "GET",
            hospital_path,
            h2
        )) == []
    )

    check(
        "Cross-hospital revocation blocked",
        revoke(mid, h2).status_code == 404
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = ""

    check(
        "Removing hospital approval disables authorization",
        memberships(u1)[0]["driver_authorized"] is False
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1"

    with factory() as db:

        db.add(Ambulance(
            id=1,
            hospital_id=1,
            registration_number="TEST001",
            registration_key="TEST001",
            ambulance_type="BLS",
        ))

        db.commit()

        db.add(Assignment(
            ambulance_id=1,
            hospital_id=1,
            driver_user_id=1,
        ))

        db.commit()

    check(
        "Assigned driver revocation blocked",
        revoke(mid).status_code == 409
    )

    with factory() as db:
        db.delete(db.get(Assignment, 1))
        db.get(Membership, mid).duty_status = "ON_DUTY"
        db.commit()

    check(
        "On-duty driver revocation blocked",
        revoke(mid).status_code == 409
    )

    with factory() as db:
        db.get(Membership, mid).duty_status = "OFF_DUTY"
        db.commit()

    check(
        "Driver authorization revoked",
        revoke(mid).status_code == 200
    )

    check(
        "Revoked driver no longer authorized",
        memberships(u1)[0]["driver_authorized"] is False
    )

    check(
        "Revocation replay safe",
        revoke(mid).status_code == 200
    )

    check(
        "Old invitation cannot restore authorization",
        respond(iid, u1).status_code == 409
    )

    second = data(invite("u2@example.org"))
    iid2 = second["id"]

    check(
        "Driver can reject invitation",
        respond(iid2, u2, "reject").status_code == 200
    )

    check(
        "Rejected driver not authorized",
        memberships(u2)[0]["driver_authorized"] is False
    )

    check(
        "Rejected invitation cannot be accepted",
        respond(iid2, u2).status_code == 409
    )

    third = data(invite("u3@example.org"))
    iid3 = third["id"]

    with factory() as db:
        db.get(Invitation, iid3).expires_at = (
            utc_now() - timedelta(minutes=1)
        )
        db.commit()

    check(
        "Expired invitation blocked",
        respond(iid3, u3).status_code == 409
    )

    replacement = invite("u3@example.org")

    check(
        "Expired invitation can be replaced",
        replacement.status_code == 201
    )

    new_id = data(replacement)["id"]

    check(
        "New invitation has separate identity",
        new_id != iid3
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = ""

    check(
        "Unverified hospital invitation cannot be accepted",
        respond(new_id, u3).status_code == 403
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1"

    check(
        "Valid replacement invitation accepted",
        respond(new_id, u3).status_code == 200
    )

    with factory() as db:
        db.get(Hospital, 1).is_active = False
        db.commit()

    check(
        "Inactive hospital disables driver authorization",
        memberships(u3)[0]["driver_authorized"] is False
    )

    print("\n=== FINAL RESULT ===")
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("DRIVER AUTHORIZATION TEST: PASS")
    print("Live TiDB modified: NO")
