import os
import sys

from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emergency_isolation import isolated
from fastapi import FastAPI
from fastapi.testclient import TestClient

with isolated(mysql=False) as factory:

    from app.routers import (
        ambulances,
        ambulance_drivers,
        ambulance_duty,
        ambulance_dispatch,
        hospitals,
        accidents,
    )

    from app.models import (
        Hospital,
        User,
        Vehicle,
        Accident,
        HospitalEmergencyAlert as Alert,
        Ambulance,
        HospitalDriverMembership as Membership,
        AmbulanceDriverAssignment as Assignment,
        AmbulanceDispatch as Dispatch,
        AmbulanceActiveReservation as Reservation,
        AmbulanceStatusHistory as History,
    )

    from app.models.ambulance import utc_now
    from app.utils.security import create_access_token

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1,2"

    app = FastAPI()

    for module in (
        ambulances,
        ambulance_drivers,
        ambulance_duty,
        ambulance_dispatch,
        hospitals,
        accidents,
    ):
        app.include_router(module.router)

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
                name=f"Isolated Hospital {i}",
                email=f"h{i}@example.org",
                phone_number="0000000000",
                password_hash="test-only",
                address="Isolated",
                total_ambulances=3,
                available_ambulances=3,
                is_active=True,
            ))

        for i in range(1, 5):

            db.add(User(
                id=i,
                full_name=f"Isolated User {i}",
                email=f"u{i}@example.org",
                phone_number=f"000000000{i}",
                password_hash="test-only",
                is_active=True,
            ))

        db.commit()

        for i in range(1, 4):

            db.add(Ambulance(
                id=i,
                hospital_id=1 if i < 3 else 2,
                registration_number=f"TEST{i:03d}",
                registration_key=f"TEST{i:03d}",
                ambulance_type="BLS",
            ))

        db.add(Vehicle(
            id=1,
            user_id=4,
            name="Victim Vehicle",
            vehicle_number="VICTIM001",
            status="unavailable",
        ))

        db.commit()

        for i in range(1, 4):

            db.add(Membership(
                id=i,
                hospital_id=1 if i < 3 else 2,
                user_id=i,
                status="ACCEPTED",
                duty_status="ON_DUTY",
                accepted_at=utc_now(),
            ))

        db.commit()

        for i in range(1, 4):

            db.add(Assignment(
                ambulance_id=i,
                hospital_id=1 if i < 3 else 2,
                driver_user_id=i,
            ))

        for i in range(1, 4):

            db.add(Accident(
                id=i,
                vehicle_id=1,
                date_str="test",
                time_str="test",
                latitude=21.1458 if i != 3 else None,
                longitude=79.0882 if i != 3 else None,
                status="emergency_sent",
            ))

        db.commit()

        for i in range(1, 4):

            for hid in (1, 2):

                db.add(Alert(
                    id=(i - 1) * 2 + hid,
                    hospital_id=hid,
                    accident_id=i,
                    damage_severity="Test",
                    status="PENDING",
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
    victim = token("user", 4)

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

    def error(response):
        return response.json()["error"]["code"]

    def dispatch(alert_id, aid, auth=h1, rid=None):

        return req(
            "POST",
            f"/api/hospitals/alerts/{alert_id}/dispatch-registered",
            auth,
            {
                "ambulance_id": aid,
                "request_id": rid or str(uuid4()),
            },
        )

    check(
        "Unauthenticated dispatch blocked",
        dispatch(1, 1, None).status_code == 401
    )

    check(
        "Normal user cannot dispatch ambulance",
        dispatch(1, 1, u1).status_code == 401
    )

    check(
        "Cross-hospital alert access blocked",
        dispatch(1, 3, h2).status_code == 404
    )

    check(
        "Cross-hospital ambulance blocked",
        dispatch(1, 3).status_code == 409
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = ""

    check(
        "Unverified hospital dispatch blocked",
        dispatch(1, 1).status_code == 403
    )

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1,2"

    response = dispatch(5, 1)

    check(
        "Missing victim location blocked",
        response.status_code == 409
        and error(response) == "LOCATION_UNAVAILABLE"
    )

    response = dispatch(1, 1)

    check(
        "Dispatch without live GPS blocked",
        response.status_code == 409
        and error(response) == "GPS_NOT_READY"
    )

    with factory() as db:

        assert db.query(Dispatch).count() == 0
        assert db.query(Reservation).count() == 0
        assert db.query(History).count() == 0

    check("Rejected dispatch left no records", True)

    with factory() as db:

        db.get(Membership, 1).duty_status = "OFF_DUTY"

        db.commit()

    check(
        "Off-duty driver dispatch blocked",
        dispatch(1, 1).status_code == 409
    )

    with factory() as db:

        db.get(Membership, 1).duty_status = "ON_DUTY"
        db.get(Ambulance, 1).fleet_status = "MAINTENANCE"

        db.commit()

    check(
        "Maintenance ambulance dispatch blocked",
        dispatch(1, 1).status_code == 409
    )

    with factory() as db:

        db.get(Ambulance, 1).fleet_status = "OPERATIONAL"

        db.commit()

    rid = str(uuid4())

    # Mock GPS readiness only in this isolated process.

    with patch.object(
        ambulance_dispatch,
        "gps_ready",
        return_value=True,
    ):

        response = dispatch(1, 1, rid=rid)

        assert response.status_code == 201, response.text

        did = data(response)["id"]

        check(
            "Valid dispatch created",
            data(response)["status"] == "ASSIGNED"
        )

        check(
            "Initial receiving hospital correct",
            data(response)["receiving_hospital_id"] == 1
        )

        check(
            "Correct assigned driver",
            data(response)["driver_user_id"] == 1
        )

        check(
            "Same request replay returns original dispatch",
            data(dispatch(1, 1, rid=rid))["id"] == did
        )

        check(
            "Request ID reuse with different ambulance blocked",
            dispatch(1, 2, rid=rid).status_code == 409
        )

        check(
            "Same accident second dispatch blocked",
            dispatch(1, 2).status_code == 409
        )

        check(
            "Competing hospital dispatch blocked",
            dispatch(2, 3, h2).status_code == 409
        )

        check(
            "Reserved ambulance cannot take another emergency",
            dispatch(3, 1).status_code == 409
        )

    with factory() as db:

        assert db.query(Dispatch).count() == 1

        assert db.query(Reservation).count() == 1

        assert db.query(History).count() == 1

        assert db.get(Reservation, did).driver_user_id == 1

        assert db.get(Accident, 1).status == "ambulance_dispatched"

        assert db.get(Alert, 1).status == "DISPATCHED"

        assert db.get(Alert, 2).status == "ASSIGNED_ELSEWHERE"

        assert db.get(Alert, 1).eta_minutes is None

        assert db.get(Hospital, 1).available_ambulances == 3

    check(
        "Dispatch reservation and history committed together",
        True
    )

    check(
        "Competing alerts updated and no fake ETA",
        True
    )

    check(
        "Managed dispatch visible to owning hospital",
        len(data(req(
            "GET",
            "/api/hospitals/dispatches",
            h1
        ))) == 1
    )

    check(
        "Other hospital cannot see dispatch",
        data(req(
            "GET",
            "/api/hospitals/dispatches",
            h2
        )) == []
    )

    driver_path = "/api/users/driver/dispatches/active"

    check(
        "Assigned driver receives active dispatch",
        data(req(
            "GET", driver_path, u1
        ))["dispatch"]["id"] == did
    )

    check(
        "Other driver cannot see active rescue",
        data(req(
            "GET", driver_path, u2
        ))["active"] is False
    )

    check(
        "Active managed rescue prevents duty stop",
        req(
            "POST",
            "/api/users/driver/duty/stop",
            u1,
        ).status_code == 409
    )

    check(
        "Active rescue prevents accident cancellation",
        req(
            "PUT",
            "/api/accidents/1/cancel",
            victim,
        ).status_code == 409
    )

    response = req(
        "POST",
        "/api/hospitals/alerts/1/admit",
        h1,
        {"notes": "Isolated test"},
    )

    check(
        "Legacy admission cannot bypass managed handover",
        response.status_code == 409
        and error(response) == "MANAGED_HANDOVER_REQUIRED"
    )

    with factory() as db:

        assert db.query(Reservation).count() == 1

        assert db.query(Dispatch).count() == 1

        assert db.get(Dispatch, did).status == "ASSIGNED"

        assert db.get(Alert, 1).status == "DISPATCHED"

        assert db.get(Membership, 1).duty_status == "ON_DUTY"

    check("Blocked operations preserved active rescue", True)

    check(
        "GPS mock removed after isolated testing",
        ambulance_dispatch.gps_ready(None, None, None) is False
    )

    print("\n=== FINAL RESULT ===")
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("ATOMIC DISPATCH API TEST: PASS")
    print("Production GPS guard: ENABLED")
    print("Live TiDB modified: NO")
