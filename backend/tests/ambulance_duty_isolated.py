import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emergency_isolation import isolated
from fastapi import FastAPI
from fastapi.testclient import TestClient

with isolated(mysql=False) as factory:

    from app.routers import (
        ambulances,
        ambulance_drivers,
        ambulance_duty,
    )

    from app.models import (
        Hospital,
        User,
        Ambulance,
        Accident,
        Vehicle,
        HospitalEmergencyAlert,
        HospitalDriverMembership as Membership,
        AmbulanceDriverAssignment as Assignment,
    )

    from app.utils.security import create_access_token

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1,2"

    app = FastAPI()

    for router in (
        ambulances.router,
        ambulance_drivers.router,
        ambulance_duty.router,
    ):
        app.include_router(router)

    client = TestClient(app)
    passed = []

    def check(label, condition):
        assert condition, label
        passed.append(label)
        print("PASS:", label)

    with factory() as db:

        for i in range(1, 3):
            db.add(Hospital(
                id=i,
                name=f"Hospital {i}",
                email=f"h{i}@example.org",
                phone_number="0000000000",
                password_hash="test-only",
                address="Isolated",
                is_active=True,
            ))

        for i in range(1, 4):
            db.add(User(
                id=i,
                full_name=f"Driver {i}",
                email=f"u{i}@example.org",
                phone_number=f"000000000{i}",
                password_hash="test-only",
                is_active=True,
            ))

        db.commit()

    def token(role, i):
        prefix = "h" if role == "hospital" else "u"

        return create_access_token({
            "sub": f"{prefix}{i}@example.org",
            "role": role,
        })

    h1 = token("hospital", 1)
    h2 = token("hospital", 2)
    u1 = token("user", 1)
    u2 = token("user", 2)
    u3 = token("user", 3)

    fleet = "/api/hospitals/ambulances"
    drivers = "/api/hospitals/drivers"
    user = "/api/users/driver"
    duty = user + "/duty"

    def req(method, path, auth=None, body=None):

        return client.request(
            method,
            path,
            headers={
                "Authorization": "Bearer " + auth
            } if auth else {},
            json=body,
        )

    def data(response):
        return response.json()["data"]

    def create_ambulance(registration, auth=h1):

        response = req(
            "POST", fleet, auth,
            {
                "registration_number": registration,
                "ambulance_type": "BLS",
            },
        )

        assert response.status_code == 201

        return data(response)["id"]

    def invite(number, auth=h1):

        response = req(
            "POST", drivers + "/invite",
            auth,
            {"email": f"u{number}@example.org"},
        )

        assert response.status_code == 201

        return data(response)

    def accept(invitation, auth):

        response = req(
            "POST",
            user + f"/invitations/{invitation}/accept",
            auth,
        )

        assert response.status_code == 200

    def assign(aid, mid, auth=h1):

        return req(
            "POST",
            fleet + f"/{aid}/assign-driver",
            auth,
            {"membership_id": mid},
        )

    def unassign(aid, auth=h1):

        return req(
            "DELETE",
            fleet + f"/{aid}/assign-driver",
            auth,
        )

    def start(auth):
        return req("POST", duty + "/start", auth)

    def stop(auth):
        return req("POST", duty + "/stop", auth)

    def current(auth):
        return data(req("GET", duty, auth))

    a1 = create_ambulance("TEST001")
    a2 = create_ambulance("TEST002")
    a3 = create_ambulance("TEST003", h2)

    first = invite(1)
    second = invite(2)

    m1 = first["membership_id"]
    m2 = second["membership_id"]

    check(
        "Unauthenticated duty request blocked",
        req("GET", duty).status_code == 401
    )

    check(
        "Hospital cannot start driver duty",
        start(h1).status_code == 401
    )

    check(
        "Driver initially unassigned",
        current(u1)["assigned"] is False
    )

    check(
        "Duty without assignment blocked",
        start(u1).status_code == 409
    )

    check(
        "Pending driver assignment blocked",
        assign(a1, m1).status_code == 403
    )

    accept(first["id"], u1)
    accept(second["id"], u2)

    check(
        "Normal user cannot assign driver",
        assign(a1, m1, u1).status_code == 401
    )

    check(
        "Cross-hospital membership blocked",
        assign(a3, m1, h2).status_code == 404
    )

    check(
        "Cross-hospital ambulance blocked",
        assign(a3, m1, h1).status_code == 404
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = ""

    check(
        "Unverified hospital cannot assign",
        assign(a1, m1).status_code == 403
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1,2"

    check(
        "Valid driver assignment",
        assign(a1, m1).status_code == 201
    )

    check(
        "Repeated assignment safe",
        assign(a1, m1).status_code == 200
    )

    check(
        "Second driver on ambulance blocked",
        assign(a1, m2).status_code == 409
    )

    check(
        "Second ambulance for driver blocked",
        assign(a2, m1).status_code == 409
    )

    other = invite(1, h2)
    accept(other["id"], u1)

    check(
        "Cross-hospital double assignment blocked",
        assign(a3, other["membership_id"], h2).status_code == 409
    )

    check(
        "Assigned ambulance visible to driver",
        current(u1)["ambulance_id"] == a1
    )

    check(
        "Other driver has no ambulance",
        current(u2)["assigned"] is False
    )

    check(
        "Driver initially off duty",
        current(u1)["duty_status"] == "OFF_DUTY"
    )

    check(
        "Duty start successful",
        start(u1).status_code == 200
    )

    check(
        "On-duty state persisted",
        current(u1)["duty_status"] == "ON_DUTY"
    )

    check(
        "No fabricated GPS",
        current(u1)["connectivity_status"] == "UNAVAILABLE"
    )

    check(
        "On-duty alone not dispatch-ready",
        current(u1)["dispatch_ready"] is False
    )

    check(
        "Repeated duty start safe",
        start(u1).status_code == 200
    )

    check(
        "On-duty unassignment blocked",
        unassign(a1).status_code == 409
    )

    check(
        "On-duty revocation blocked",
        req(
            "POST",
            drivers + f"/{m1}/revoke",
            h1,
        ).status_code == 409
    )

    with factory() as db:

        vehicle = Vehicle(
            user_id=3,
            name="Isolated victim vehicle",
            vehicle_number="TEST-VICTIM",
            status="unavailable",
        )

        db.add(vehicle)
        db.flush()

        accident = Accident(
            vehicle_id=vehicle.id,
            date_str="test",
            time_str="test",
            status="ambulance_dispatched",
        )

        db.add(accident)
        db.flush()

        alert = HospitalEmergencyAlert(
            hospital_id=1,
            accident_id=accident.id,
            damage_severity="Test",
            status="DISPATCHED",
            ambulance_number="TEST001",
        )

        db.add(alert)
        db.commit()

        alert_id = alert.id

    check(
        "Active emergency prevents duty stop",
        stop(u1).status_code == 409
    )

    check(
        "Active emergency preserves duty status",
        current(u1)["duty_status"] == "ON_DUTY"
    )

    with factory() as db:
        db.get(HospitalEmergencyAlert, alert_id).status = "ADMITTED"
        db.commit()

    check(
        "Duty stop successful after emergency",
        stop(u1).status_code == 200
    )

    check(
        "Off-duty state persisted",
        current(u1)["duty_status"] == "OFF_DUTY"
    )

    check(
        "Repeated duty stop safe",
        stop(u1).status_code == 200
    )

    check(
        "Cross-hospital unassignment blocked",
        unassign(a1, h2).status_code == 404
    )

    check(
        "Valid unassignment successful",
        unassign(a1).status_code == 200
    )

    check(
        "Driver assignment removed",
        current(u1)["assigned"] is False
    )

    check(
        "Repeated unassignment safe",
        unassign(a1).status_code == 200
    )

    check(
        "Ambulance reassigned to another driver",
        assign(a1, m2).status_code == 201
    )

    check(
        "New driver sees assigned ambulance",
        current(u2)["ambulance_id"] == a1
    )

    check(
        "Old driver cannot start duty",
        start(u1).status_code == 409
    )

    with factory() as db:
        db.get(Ambulance, a1).fleet_status = "MAINTENANCE"
        db.commit()

    check(
        "Maintenance ambulance cannot start duty",
        start(u2).status_code == 409
    )

    with factory() as db:
        db.get(Ambulance, a1).fleet_status = "OPERATIONAL"
        db.commit()

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = ""

    check(
        "Unverified hospital disables duty start",
        start(u2).status_code == 403
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1,2"

    with factory() as db:
        db.get(User, 2).is_active = False
        db.commit()

    check(
        "Inactive driver blocked",
        start(u2).status_code == 401
    )

    with factory() as db:
        assert db.query(Assignment).count() == 1
        assert db.query(Ambulance).count() == 3

    check("Database assignment integrity", True)

    print("\n=== FINAL RESULT ===")
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("AMBULANCE DUTY TEST: PASS")
    print("Live TiDB modified: NO")
