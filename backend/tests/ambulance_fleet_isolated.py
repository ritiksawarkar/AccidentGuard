import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from emergency_isolation import isolated
from fastapi import FastAPI
from fastapi.testclient import TestClient

with isolated(mysql=False) as factory:

    from app.routers import ambulances
    from app.models import (
        Hospital,
        User,
        Ambulance,
        HospitalDriverMembership,
        AmbulanceDriverAssignment,
    )
    from app.utils.security import create_access_token
    from app.models.ambulance import utc_now

    app = FastAPI()
    app.include_router(ambulances.router)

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
                name=f"Test Hospital {i}",
                email=f"hospital{i}@example.org",
                phone_number="0000000000",
                password_hash="test-only",
                address="Isolated test",
                is_active=True,
            ))

        db.add(User(
            id=1,
            full_name="Test Driver",
            email="driver@example.org",
            phone_number="0000000001",
            password_hash="test-only",
            is_active=True,
        ))

        db.commit()

    h1 = create_access_token({
        "sub": "hospital1@example.org",
        "role": "hospital",
        "hospital_id": 1,
    })

    h2 = create_access_token({
        "sub": "hospital2@example.org",
        "role": "hospital",
        "hospital_id": 2,
    })

    user = create_access_token({
        "sub": "driver@example.org",
        "role": "user",
        "user_id": 1,
    })

    base = "/api/hospitals/ambulances"

    def request(method, token=h1, suffix="", body=None):
        headers = (
            {"Authorization": "Bearer " + token}
            if token else {}
        )

        return client.request(
            method,
            base + suffix,
            headers=headers,
            json=body,
        )

    def data(response):
        return response.json()["data"]

    check(
        "Missing authentication blocked",
        request("GET", None).status_code == 401
    )

    check(
        "Invalid JWT blocked",
        request("GET", "invalid").status_code == 401
    )

    check(
        "Normal user cannot manage hospital fleet",
        request("GET", user).status_code == 401
    )

    check(
        "Initial fleet empty",
        data(request("GET")) == []
    )

    payload = {
        "registration_number": "TEST-001",
        "display_name": "Test Ambulance",
        "ambulance_type": "BLS",
    }

    response = request("POST", body=payload)

    check(
        "Ambulance creation",
        response.status_code == 201
    )

    ambulance = data(response)
    aid = ambulance["id"]

    check(
        "Correct hospital ownership",
        ambulance["hospital_id"] == 1
    )

    check(
        "No fake GPS connectivity",
        ambulance["connectivity_status"] == "UNAVAILABLE"
    )

    check(
        "Not dispatch-ready without driver and GPS",
        ambulance["dispatch_ready"] is False
    )

    check(
        "Duplicate registration blocked",
        request("POST", body=payload).status_code == 409
    )

    duplicate = dict(payload)
    duplicate["registration_number"] = "test 001"

    check(
        "Normalized duplicate registration blocked",
        request("POST", h2, body=duplicate).status_code == 409
    )

    invalid = dict(payload)
    invalid["registration_number"] = "ABC"

    check(
        "Invalid registration blocked",
        request("POST", body=invalid).status_code == 422
    )

    invalid = dict(payload)
    invalid["ambulance_type"] = "INVALID"

    check(
        "Invalid ambulance type blocked",
        request("POST", body=invalid).status_code == 422
    )

    invalid = dict(payload)
    invalid["hospital_id"] = 2

    check(
        "Injected hospital ownership blocked",
        request("POST", body=invalid).status_code == 422
    )

    check(
        "Fleet list returns owned ambulance",
        len(data(request("GET"))) == 1
    )

    check(
        "Other hospital fleet isolated",
        data(request("GET", h2)) == []
    )

    path = f"/{aid}"

    check(
        "Ambulance detail retrieved",
        request("GET", suffix=path).status_code == 200
    )

    check(
        "Cross-hospital read blocked",
        request("GET", h2, path).status_code == 404
    )

    check(
        "Cross-hospital update blocked",
        request(
            "PATCH", h2, path,
            {"display_name": "Unauthorized"}
        ).status_code == 404
    )

    check(
        "Cross-hospital delete blocked",
        request("DELETE", h2, path).status_code == 404
    )

    check(
        "Empty update rejected",
        request("PATCH", suffix=path, body={}).status_code == 422
    )

    check(
        "Null required field rejected",
        request(
            "PATCH", suffix=path,
            body={"fleet_status": None}
        ).status_code == 422
    )

    check(
        "Fake BUSY status rejected",
        request(
            "PATCH", suffix=path,
            body={"fleet_status": "BUSY"}
        ).status_code == 422
    )

    response = request(
        "PATCH",
        suffix=path,
        body={"fleet_status": "MAINTENANCE"}
    )

    check(
        "Maintenance status persisted",
        response.status_code == 200
        and data(response)["fleet_status"] == "MAINTENANCE"
    )

    response = request(
        "PATCH",
        suffix=path,
        body={"fleet_status": "OPERATIONAL"}
    )

    check(
        "Operational status restored",
        response.status_code == 200
    )

    with factory() as db:

        db.add(HospitalDriverMembership(
            hospital_id=1,
            user_id=1,
            status="ACCEPTED",
            accepted_at=utc_now(),
        ))

        db.commit()

        db.add(AmbulanceDriverAssignment(
            ambulance_id=aid,
            hospital_id=1,
            driver_user_id=1,
        ))

        db.commit()

    check(
        "Assigned driver visible",
        data(request("GET", suffix=path))["driver_user_id"] == 1
    )

    check(
        "Assigned ambulance editing blocked",
        request(
            "PATCH", suffix=path,
            body={"fleet_status": "MAINTENANCE"}
        ).status_code == 409
    )

    check(
        "Assigned ambulance deletion blocked",
        request("DELETE", suffix=path).status_code == 409
    )

    with factory() as db:
        db.delete(db.get(AmbulanceDriverAssignment, aid))
        db.commit()

    response = request("DELETE", suffix=path)

    check(
        "Soft deactivation",
        response.status_code == 200
        and data(response)["is_active"] is False
    )

    check(
        "Inactive ambulance hidden by default",
        data(request("GET")) == []
    )

    check(
        "Inactive ambulance history preserved",
        len(data(request(
            "GET", suffix="?include_inactive=true"
        ))) == 1
    )

    check(
        "Repeated deactivation safe",
        request("DELETE", suffix=path).status_code == 200
    )

    with factory() as db:

        check(
            "Database record preserved",
            db.get(Ambulance, aid) is not None
        )

        db.get(Hospital, 2).is_active = False
        db.commit()

    check(
        "Inactive hospital blocked",
        request("GET", h2).status_code == 401
    )

    print("\n=== FINAL RESULT ===")
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("FLEET API TEST: PASS")
    print("Live TiDB modified: NO")
