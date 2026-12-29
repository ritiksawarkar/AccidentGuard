import os
import sys

from pathlib import Path
from uuid import uuid4
from datetime import timedelta, timezone
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from unittest.mock import patch as isolation_patch
import emergency_isolation
from contextlib import contextmanager

@contextmanager
def isolated(mysql=True):

    assert mysql is True

    def create_empty_schema(engine, metadata):

        assert engine.url.host == "127.0.0.1"
        assert engine.url.database.startswith("agtest_")

        metadata.create_all(engine)

        print("PASS: Empty private MySQL schema initialized")

    with isolation_patch.object(
        emergency_isolation,
        "migrate",
        side_effect=create_empty_schema,
    ):
        with emergency_isolation.isolated(
            mysql=True
        ) as factory:
            yield factory

from fastapi import FastAPI
from fastapi.testclient import TestClient

with isolated(mysql=True) as factory:

    from app.routers import (
        ambulances,
        ambulance_drivers,
        ambulance_duty,
        ambulance_dispatch,
        ambulance_gps,
        ambulance_tracking,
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

    os.environ["AMBULANCE_VERIFIED_HOSPITAL_IDS"] = "1,2"

    app = FastAPI()

    for module in (
        ambulances,
        ambulance_drivers,
        ambulance_duty,
        ambulance_dispatch,
        ambulance_gps,
        ambulance_tracking,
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

    from app.utils.security import create_access_token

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


    from app.models import (
        AmbulanceLatestLocation as Latest,
        AmbulanceLocation as Location,
    )

    upload_path = "/api/users/driver/gps/location"
    latest_path = "/api/users/driver/gps/latest"

    base_time = utc_now().replace(
        microsecond=0
    ) + timedelta(seconds=10)

    def upload(
        sequence=1,
        offset=0,
        auth=u1,
        captured_offset=None,
        **changes,
    ):

        now = base_time + timedelta(seconds=offset)

        captured = base_time + timedelta(
            seconds=(
                offset
                if captured_offset is None
                else captured_offset
            )
        )

        body = {
            "sequence_number": sequence,
            "latitude": 21.145812345,
            "longitude": 79.088212345,
            "accuracy_m": 8.5,
            "speed_mps": 12.5,
            "bearing_deg": 180.0,
            "altitude_m": 310.0,
            "captured_at": captured.replace(
                tzinfo=timezone.utc
            ).isoformat(),
            "is_mock": False,
        }

        body.update(changes)

        with patch.object(
            ambulance_gps,
            "utc_now",
            return_value=now,
        ):

            return req(
                "POST",
                upload_path,
                auth,
                body,
            )

    def latest(auth=u1, offset=0):

        with patch.object(
            ambulance_gps,
            "utc_now",
            return_value=base_time + timedelta(
                seconds=offset
            ),
        ):

            return req(
                "GET",
                latest_path,
                auth,
            )

    def expect(label, response, status, code=None):

        assert response.status_code == status, (
            label,
            response.status_code,
            response.text,
        )

        if code is not None:

            assert error(response) == code, (
                label,
                response.text,
            )

        check(label, True)

    expect(
        "Unauthenticated GPS upload blocked",
        upload(auth=None),
        401,
    )

    expect(
        "Hospital cannot upload driver GPS",
        upload(auth=h1),
        401,
    )

    expect(
        "Unassigned user cannot upload GPS",
        upload(auth=victim),
        403,
    )

    check(
        "Initial GPS location unavailable",
        data(latest())["location_available"] is False,
    )

    expect(
        "Mock location blocked",
        upload(is_mock=True),
        422,
        "MOCK_LOCATION",
    )

    expect(
        "Invalid latitude blocked",
        upload(latitude=91),
        422,
    )

    expect(
        "Invalid longitude blocked",
        upload(longitude=181),
        422,
    )

    expect(
        "Invalid accuracy blocked",
        upload(accuracy_m=-1),
        422,
    )

    expect(
        "Invalid sequence blocked",
        upload(sequence=0),
        422,
    )

    expect(
        "Injected ambulance identity blocked",
        upload(ambulance_id=3),
        422,
    )

    expect(
        "Expired GPS sample blocked",
        upload(captured_offset=-120),
        422,
        "LOCATION_EXPIRED",
    )

    expect(
        "Future GPS sample blocked",
        upload(captured_offset=20),
        422,
        "INVALID_LOCATION_TIME",
    )

    with factory() as db:

        db.get(Membership, 1).duty_status = "OFF_DUTY"
        db.commit()

    expect(
        "Off-duty driver GPS blocked",
        upload(),
        403,
    )

    with factory() as db:

        db.get(Membership, 1).duty_status = "ON_DUTY"
        db.commit()

    response = upload()

    expect(
        "Valid authenticated GPS accepted",
        response,
        200,
    )

    location = data(response)

    check(
        "Correct assigned ambulance selected",
        location["ambulance_id"] == 1,
    )

    check(
        "Fresh GPS connectivity online",
        location["connectivity"] == "ONLINE",
    )

    check(
        "Accurate GPS quality ready",
        location["gps_quality_ready"] is True,
    )

    check(
        "Idle tracking does not create history",
        location["history_saved"] is False,
    )

    session_id = location["tracking_session_id"]

    expect(
        "Duplicate sequence rejected",
        upload(sequence=1, offset=5),
        409,
        "DUPLICATE_OR_OLD_SAMPLE",
    )

    expect(
        "Older capture timestamp rejected",
        upload(
            sequence=2,
            offset=5,
            captured_offset=-1,
        ),
        409,
        "OUT_OF_ORDER_LOCATION",
    )

    other_login = token("user", 1)

    expect(
        "Second login cannot overwrite tracking",
        upload(
            sequence=2,
            offset=5,
            auth=other_login,
        ),
        409,
        "TRACKING_SESSION_CONFLICT",
    )

    check(
        "Second login cannot read tracking session",
        data(
            latest(auth=other_login)
        )["location_available"] is False,
    )

    check(
        "Other driver cannot see this ambulance",
        data(
            latest(auth=u2)
        )["location_available"] is False,
    )

    response = upload(
        sequence=2,
        offset=5,
        accuracy_m=80,
    )

    expect(
        "Poor accuracy location stored",
        response,
        200,
    )

    check(
        "Poor accuracy not dispatch quality",
        data(response)["gps_quality_ready"] is False,
    )

    response = upload(
        sequence=3,
        offset=10,
    )

    expect(
        "New valid GPS replaces old location",
        response,
        200,
    )

    check(
        "Tracking session remains stable",
        data(response)["tracking_session_id"]
        == session_id,
    )

    check(
        "GPS becomes stale after 15 seconds",
        data(latest(offset=26))["connectivity"]
        == "STALE",
    )

    check(
        "GPS becomes offline after 60 seconds",
        data(latest(offset=71))["connectivity"]
        == "OFFLINE",
    )

    with factory() as db:

        assert db.query(Latest).count() == 1

        assert db.query(Location).count() == 0

        assert db.get(
            Latest, 1
        ).sequence_number == 3

    check(
        "Rejected samples did not overwrite latest GPS",
        True,
    )

    # Simulate dispatch readiness only within this test.
    with patch.object(
        ambulance_dispatch,
        "gps_ready",
        return_value=True,
    ):

        response = dispatch(1, 1)

        assert response.status_code == 201, response.text

        dispatch_id = data(response)["id"]

    response = upload(
        sequence=4,
        offset=15,
    )

    expect(
        "Active rescue GPS accepted",
        response,
        200,
    )

    check(
        "Dispatch ID resolved by backend",
        data(response)["dispatch_id"] == dispatch_id,
    )

    check(
        "First rescue historical sample saved",
        data(response)["history_saved"] is True,
    )

    response = upload(
        sequence=5,
        offset=20,
    )

    expect(
        "Five-second live update accepted",
        response,
        200,
    )

    check(
        "Historical sampling prevents extra insert",
        data(response)["history_saved"] is False,
    )

    response = upload(
        sequence=6,
        offset=30,
    )

    expect(
        "Next historical interval accepted",
        response,
        200,
    )

    check(
        "Fifteen-second history sample saved",
        data(response)["history_saved"] is True,
    )

    with factory() as db:

        assert db.query(Latest).count() == 1

        assert db.query(Location).count() == 2

        assert db.get(
            Latest, 1
        ).sequence_number == 6

        assert db.query(Location).filter_by(
            dispatch_id=dispatch_id
        ).count() == 2

    check(
        "Persistent GPS history linked to rescue",
        True,
    )

    expect(
        "Active rescue prevents duty stop",
        req(
            "POST",
            "/api/users/driver/duty/stop",
            u1,
        ),
        409,
    )

    check(
        "Production dispatch remains GPS guarded",
        ambulance_dispatch.gps_ready(
            None, None, None
        ) is False,
    )


    from app.utils.security import hash_password

    password = "IsolatedRecoveryTest123!"

    with factory() as db:

        db.get(User, 1).password_hash = hash_password(
            password
        )

        db.commit()

    recovery_path = "/api/users/driver/gps/recover"

    def recover(
        auth=other_login,
        offset=100,
        sequence=1,
        supplied_password=password,
        captured_offset=None,
        **changes,
    ):

        now = base_time + timedelta(seconds=offset)

        captured = base_time + timedelta(
            seconds=(
                offset
                if captured_offset is None
                else captured_offset
            )
        )

        body = {
            "sequence_number": sequence,
            "latitude": 21.146123456,
            "longitude": 79.089123456,
            "accuracy_m": 9.0,
            "speed_mps": 10.0,
            "bearing_deg": 180.0,
            "altitude_m": 310.0,
            "captured_at": captured.replace(
                tzinfo=timezone.utc
            ).isoformat(),
            "is_mock": False,
            "password": supplied_password,
        }

        body.update(changes)

        with patch.object(
            ambulance_gps,
            "utc_now",
            return_value=now,
        ):

            return req(
                "POST",
                recovery_path,
                auth,
                body,
            )

    expect(
        "Unauthenticated recovery blocked",
        recover(auth=None),
        401,
    )

    expect(
        "Hospital cannot recover driver session",
        recover(auth=h1),
        401,
    )

    expect(
        "Unassigned user recovery blocked",
        recover(auth=victim),
        403,
    )

    expect(
        "Mock GPS recovery blocked",
        recover(is_mock=True),
        422,
        "MOCK_LOCATION",
    )

    response = recover(
        auth=u1,
        offset=35,
        sequence=1,
    )

    expect(
        "Same login can resume tracking",
        response,
        200,
    )

    check(
        "Resume returns correct next sequence",
        data(response)["next_sequence_number"] == 7,
    )

    check(
        "Resume preserves existing session",
        data(response)["tracking_session_id"]
        == session_id
        and data(response)["recovered"] is False,
    )

    expect(
        "Online tracking takeover blocked",
        recover(offset=35),
        409,
        "TRACKING_STILL_ACTIVE",
    )

    expect(
        "Stale tracking takeover blocked before timeout",
        recover(offset=60),
        409,
        "TRACKING_STILL_ACTIVE",
    )

    expect(
        "Incorrect recovery password blocked",
        recover(
            offset=100,
            supplied_password="wrong-password",
        ),
        403,
        "INVALID_CREDENTIALS",
    )

    expect(
        "Expired recovery location blocked",
        recover(
            offset=100,
            captured_offset=50,
        ),
        422,
        "FRESH_LOCATION_REQUIRED",
    )

    expect(
        "Future recovery location blocked",
        recover(
            offset=100,
            captured_offset=120,
        ),
        422,
        "FRESH_LOCATION_REQUIRED",
    )

    expect(
        "Invalid recovery sequence blocked",
        recover(
            offset=100,
            sequence=5,
        ),
        422,
        "INVALID_RECOVERY_SEQUENCE",
    )

    with factory() as db:

        assert db.get(
            Latest, 1
        ).tracking_session_id == session_id

        assert db.get(
            Latest, 1
        ).sequence_number == 6

        assert db.query(Location).count() == 2

        assert db.query(Reservation).count() == 1

    check(
        "Failed recovery preserved original rescue",
        True,
    )

    response = recover(offset=100)

    expect(
        "Offline session recovered with valid credentials",
        response,
        200,
    )

    recovered = data(response)
    new_session_id = recovered["tracking_session_id"]

    check(
        "New tracking session created",
        new_session_id != session_id
        and recovered["recovered"] is True,
    )

    check(
        "New tracking sequence initialized",
        recovered["sequence_number"] == 1
        and recovered["next_sequence_number"] == 2,
    )

    check(
        "Active dispatch preserved during recovery",
        recovered["dispatch_id"] == dispatch_id,
    )

    expect(
        "Previous login cannot overwrite recovered GPS",
        upload(
            auth=u1,
            sequence=7,
            offset=105,
        ),
        409,
        "TRACKING_SESSION_CONFLICT",
    )

    check(
        "Previous login cannot read recovered session",
        data(
            latest(auth=u1, offset=105)
        )["location_available"] is False,
    )

    expect(
        "Recovered login can upload new GPS",
        upload(
            auth=other_login,
            sequence=2,
            offset=105,
        ),
        200,
    )

    check(
        "Recovered session visible to new login",
        data(
            latest(
                auth=other_login,
                offset=105,
            )
        )["tracking_session_id"] == new_session_id,
    )

    response = recover(
        offset=110,
        auth=other_login,
    )

    expect(
        "Repeated recovery resumes without duplicate write",
        response,
        200,
    )

    check(
        "Repeated recovery returns next sequence",
        data(response)["next_sequence_number"] == 3,
    )

    with factory() as db:

        assert db.query(Dispatch).count() == 1

        assert db.query(Reservation).count() == 1

        assert db.query(Latest).count() == 1

        assert db.query(Location).count() == 3

        assert db.query(Location).filter_by(
            tracking_session_id=session_id
        ).count() == 2

        assert db.query(Location).filter_by(
            tracking_session_id=new_session_id
        ).count() == 1

        assert db.get(
            Dispatch, dispatch_id
        ).status == "ASSIGNED"

        assert db.get(
            Membership, 1
        ).duty_status == "ON_DUTY"

    check(
        "Recovery preserved reservation and GPS history",
        True,
    )

    check(
        "Production dispatch remains disabled",
        ambulance_dispatch.gps_ready(
            None, None, None
        ) is False,
    )


    from app.services import ambulance_readiness

    def readiness(aid=2, uid=2, offset=105):

        with factory() as db:

            ambulance = db.get(Ambulance, aid)
            driver = db.get(User, uid)

            with patch.object(
                ambulance_readiness,
                "utc_now",
                return_value=base_time + timedelta(
                    seconds=offset
                ),
            ):

                result = ambulance_readiness.evaluate_readiness(
                    db, ambulance, driver
                )

            db.rollback()

            return result

    check(
        "Reserved ambulance not dispatch-ready",
        readiness(aid=1, uid=1)["reason"]
        == "RESOURCE_BUSY",
    )

    check(
        "Ambulance without GPS not ready",
        readiness()["reason"] == "GPS_UNAVAILABLE",
    )

    expect(
        "Second driver uploads authenticated GPS",
        upload(
            auth=u2,
            sequence=1,
            offset=105,
        ),
        200,
    )

    check(
        "Fresh accurate GPS passes readiness",
        readiness()["ready"] is True,
    )

    check(
        "Stale GPS fails readiness",
        readiness(offset=121)["reason"]
        == "GPS_STALE",
    )

    expect(
        "Poor accuracy update accepted",
        upload(
            auth=u2,
            sequence=2,
            offset=110,
            accuracy_m=100,
        ),
        200,
    )

    check(
        "Poor accuracy prevents dispatch readiness",
        readiness(offset=110)["reason"]
        == "GPS_ACCURACY_LOW",
    )

    expect(
        "Accurate GPS update accepted",
        upload(
            auth=u2,
            sequence=3,
            offset=115,
            accuracy_m=8,
        ),
        200,
    )

    check(
        "Accurate location restores readiness",
        readiness(offset=115)["ready"] is True,
    )

    with factory() as db:

        db.get(Ambulance, 2).fleet_status = "MAINTENANCE"

        db.commit()

    check(
        "Maintenance overrides GPS readiness",
        readiness(offset=115)["reason"]
        == "AMBULANCE_UNAVAILABLE",
    )

    with factory() as db:

        db.get(Ambulance, 2).fleet_status = "OPERATIONAL"
        db.get(Latest, 2).is_mock = True

        db.commit()

    check(
        "Mock flag overrides GPS readiness",
        readiness(offset=115)["reason"]
        == "MOCK_LOCATION",
    )

    with factory() as db:

        db.get(Latest, 2).is_mock = False
        db.get(Latest, 2).driver_user_id = 1

        db.commit()

    check(
        "Previous driver GPS cannot authorize dispatch",
        readiness(offset=115)["reason"]
        == "GPS_DRIVER_MISMATCH",
    )

    with factory() as db:

        db.get(Latest, 2).driver_user_id = 2

        db.commit()

    with patch.dict(
        os.environ,
        {"AMBULANCE_ENABLE_REGISTERED_DISPATCH": "false"},
    ):

        expect(
            "Production activation flag defaults to blocked",
            dispatch(3, 2),
            409,
            "GPS_NOT_READY",
        )

    # Enable ONLY within the isolated MySQL test.

    with patch.dict(
        os.environ,
        {"AMBULANCE_ENABLE_REGISTERED_DISPATCH": "true"},
    ):

        with patch.object(
            ambulance_readiness,
            "utc_now",
            return_value=base_time + timedelta(seconds=140),
        ):

            expect(
                "Actual stale GPS blocks dispatch API",
                dispatch(3, 2),
                409,
                "GPS_NOT_READY",
            )

        with patch.object(
            ambulance_readiness,
            "utc_now",
            return_value=base_time + timedelta(seconds=115),
        ):

            response = dispatch(3, 2)

            expect(
                "Actual stored GPS authorizes dispatch API",
                response,
                201,
            )

            second_dispatch = data(response)["id"]

    with factory() as db:

        assert db.query(Dispatch).count() == 2
        assert db.query(Reservation).count() == 2

        assert db.get(
            Reservation, second_dispatch
        ).ambulance_id == 2

        assert db.get(
            Reservation, second_dispatch
        ).driver_user_id == 2

        assert db.get(
            Accident, 2
        ).status == "ambulance_dispatched"

    check(
        "GPS-based dispatch committed atomically",
        True,
    )


    from app.models import EmergencyContact

    previous_checks = len(passed)

    hospital_path = (
        f"/api/hospitals/dispatches/{dispatch_id}/tracking"
    )

    user_path = (
        f"/api/users/rescues/{dispatch_id}/tracking"
    )

    rescue_path = "/api/users/accidents/1/rescue"

    unrelated_user = token("user", 3)

    def track(path=user_path, auth=victim, offset=106):

        with patch.object(
            ambulance_tracking,
            "utc_now",
            return_value=base_time + timedelta(
                seconds=offset
            ),
        ):
            return req("GET", path, auth)

    expect(
        "Unauthenticated tracking blocked",
        track(auth=None), 401,
    )

    expect(
        "Hospital token blocked on user tracking",
        track(auth=h1), 401,
    )

    expect(
        "User token blocked on hospital tracking",
        track(path=hospital_path, auth=victim), 401,
    )

    expect(
        "Unrelated user tracking blocked",
        track(auth=unrelated_user), 404,
    )

    expect(
        "Unrelated hospital tracking blocked",
        track(path=hospital_path, auth=h2), 404,
    )

    response = track(path=hospital_path, auth=h1)

    expect(
        "Dispatching hospital tracking allowed",
        response, 200,
    )

    check(
        "Tracking response cannot be cached",
        response.headers.get("cache-control") == "no-store",
    )

    response = track()

    expect(
        "Victim tracking allowed",
        response, 200,
    )

    snapshot = data(response)

    check(
        "Correct active rescue returned",
        snapshot["dispatch_id"] == dispatch_id,
    )

    check(
        "Stored GPS coordinates returned",
        abs(
            snapshot["location"]["latitude"]
            - 21.145812345
        ) < 1e-9,
    )

    check(
        "Fresh GPS labelled online",
        snapshot["connectivity"] == "ONLINE"
        and snapshot["location"]["is_live"] is True,
    )

    check(
        "Private session identity hidden",
        "tracking_session_id" not in snapshot["location"],
    )

    check(
        "No fabricated route or ETA",
        snapshot["eta_seconds"] is None
        and snapshot["route_available"] is False,
    )

    response = track(path=rescue_path)

    expect(
        "Victim can discover active rescue",
        response, 200,
    )

    check(
        "Accident lookup returns correct dispatch",
        data(response)["dispatch_id"] == dispatch_id,
    )

    expect(
        "Unrelated user cannot discover rescue",
        track(
            path=rescue_path,
            auth=unrelated_user,
        ), 404,
    )

    with factory() as db:

        contact = EmergencyContact(
            user_id=4,
            contact_user_id=3,
            name="Isolated Emergency Contact",
            phone_number="0000000003",
            relationship_type="Family",
            status="PENDING",
            paired_at=None,
        )

        db.add(contact)
        db.flush()

        contact_id = contact.id

        db.commit()

    expect(
        "Pending contact tracking blocked",
        track(auth=unrelated_user), 404,
    )

    with factory() as db:

        db.get(
            EmergencyContact, contact_id
        ).status = "ACCEPTED"

        db.commit()

    expect(
        "Accepted but unpaired contact blocked",
        track(auth=unrelated_user), 404,
    )

    with factory() as db:

        db.get(
            EmergencyContact, contact_id
        ).paired_at = utc_now()

        db.commit()

    expect(
        "Securely paired contact tracking allowed",
        track(auth=unrelated_user), 200,
    )

    expect(
        "Paired contact can discover rescue",
        track(
            path=rescue_path,
            auth=unrelated_user,
        ), 200,
    )

    with factory() as db:

        db.get(
            EmergencyContact, contact_id
        ).status = "REVOKED"

        db.commit()

    expect(
        "Revoked contact tracking blocked",
        track(auth=unrelated_user), 404,
    )

    expect(
        "Revoked contact rescue discovery blocked",
        track(
            path=rescue_path,
            auth=unrelated_user,
        ), 404,
    )

    with patch.dict(
        os.environ,
        {"AMBULANCE_VERIFIED_HOSPITAL_IDS": "2"},
    ):

        expect(
            "Unverified hospital tracking blocked",
            track(path=hospital_path, auth=h1), 404,
        )

    with factory() as db:

        db.get(
            Dispatch, dispatch_id
        ).receiving_hospital_id = 2

        db.commit()

    expect(
        "Receiving hospital tracking allowed",
        track(path=hospital_path, auth=h2), 200,
    )

    with factory() as db:

        db.get(
            Dispatch, dispatch_id
        ).receiving_hospital_id = 1

        db.commit()

    expect(
        "Former receiving hospital access blocked",
        track(path=hospital_path, auth=h2), 404,
    )

    snapshot = data(track(offset=121))

    check(
        "Stale GPS correctly labelled",
        snapshot["connectivity"] == "STALE"
        and snapshot["location"]["is_live"] is False,
    )

    snapshot = data(track(offset=166))

    check(
        "Offline GPS preserves last known position",
        snapshot["connectivity"] == "OFFLINE"
        and snapshot["location_available"] is True
        and snapshot["location"]["is_live"] is False,
    )

    with factory() as db:

        db.get(
            Membership, 1
        ).duty_status = "OFF_DUTY"

        db.commit()

    snapshot = data(track())

    check(
        "Invalid duty prevents live GPS exposure",
        snapshot["location"]["is_live"] is False,
    )

    check(
        "Historical GPS fallback available",
        snapshot["location"]["source"]
        == "LAST_KNOWN_RESCUE_GPS",
    )

    with factory() as db:

        db.get(
            Membership, 1
        ).duty_status = "ON_DUTY"

        db.commit()

    second_path = (
        f"/api/users/rescues/{second_dispatch}/tracking"
    )

    response = track(path=second_path)

    expect(
        "Second rescue accessible to victim",
        response, 200,
    )

    check(
        "Unlinked GPS not fabricated as rescue location",
        data(response)["location_available"] is False
        and data(response)["location"] is None,
    )

    expect(
        "Second ambulance uploads rescue GPS",
        upload(
            auth=u2,
            sequence=4,
            offset=120,
        ), 200,
    )

    response = track(
        path=second_path,
        offset=121,
    )

    check(
        "Second rescue receives correct ambulance GPS",
        data(response)["location_available"] is True
        and data(response)["ambulance"]["id"] == 2,
    )

    with factory() as db:

        db.delete(
            db.get(Reservation, second_dispatch)
        )

        db.get(
            Dispatch, second_dispatch
        ).status = "COMPLETED"

        db.commit()

    expect(
        "Completed rescue live tracking blocked",
        track(
            path=second_path,
            offset=121,
        ), 404,
    )

    check(
        "First active rescue remains available",
        track().status_code == 200,
    )

    with factory() as db:

        assert db.query(Reservation).count() == 1

        assert db.get(
            Reservation, dispatch_id
        ) is not None

    check(
        "Tracking preserves active reservation",
        True,
    )


    previous_checks = len(passed)

    with factory() as db:

        gps = db.get(Latest, 1)

        rescue_id = gps.dispatch_id

        check(
            "Assigned rescue available",
            rescue_id is not None,
        )

    navigation_path = (
        f"/api/users/driver/dispatches/"
        f"{rescue_id}/navigation"
    )

    def navigation(auth):

        return req(
            "GET",
            navigation_path,
            auth,
        )

    response = navigation(other_login)

    check(
        "Assigned driver can access navigation",
        response.status_code == 200,
    )

    payload = data(response)

    check(
        "Navigation returns correct rescue",
        payload["dispatch_id"] == rescue_id,
    )

    check(
        "Navigation includes route availability",
        "route_available" in payload,
    )

    check(
        "Navigation includes route status",
        "route_status" in payload,
    )

    check(
        "Navigation includes remaining distance",
        "remaining_distance_m" in payload,
    )

    check(
        "Navigation includes estimated arrival time",
        "eta_seconds" in payload,
    )

    check(
        "Navigation does not fabricate missing route",
        payload["route_available"] is False
        and payload["route"] is None
        and payload["eta_seconds"] is None,
    )

    check(
        "Other ambulance driver denied navigation",
        navigation(u2).status_code == 404,
    )

    check(
        "Victim cannot access driver-only endpoint",
        navigation(victim).status_code == 404,
    )

    check(
        "Unrelated user denied navigation",
        navigation(unrelated_user).status_code == 404,
    )

    check(
        "Hospital token denied driver navigation",
        navigation(h1).status_code >= 400,
    )

    check(
        "Unauthenticated navigation blocked",
        navigation(None).status_code >= 400,
    )

    response = req(
        "GET",
        "/api/users/driver/dispatches/999999/navigation",
        other_login,
    )

    check(
        "Unknown rescue denied navigation",
        response.status_code == 404,
    )

    with factory() as db:

        membership = db.query(
            Membership
        ).filter_by(
            hospital_id=1,
            user_id=1,
        ).one()

        membership.duty_status = "OFF_DUTY"

        db.commit()

    check(
        "Off-duty driver denied navigation",
        navigation(other_login).status_code == 404,
    )

    with factory() as db:

        membership = db.query(
            Membership
        ).filter_by(
            hospital_id=1,
            user_id=1,
        ).one()

        membership.duty_status = "ON_DUTY"

        db.commit()

    check(
        "Authorized on-duty driver regains access",
        navigation(other_login).status_code == 200,
    )

    with factory() as db:

        check(
            "Navigation preserves rescue reservation",
            db.get(
                Reservation,
                rescue_id,
            ) is not None,
        )


    from datetime import datetime, timezone, timedelta

    from concurrent.futures import ThreadPoolExecutor

    from threading import Barrier

    from app.models import (
        Hospital,
        AmbulanceStatusHistory as History,
        AmbulanceDriverAssignment as Assignment,
    )

    from app.services.ambulance_lifecycle import (
        LifecycleError,
    )

    from app.services.ambulance_lifecycle_store import (
        apply_driver_action,
    )

    previous_checks = len(passed)

    with factory() as db:

        rescue = db.get(
            Dispatch,
            rescue_id,
        )

        check(
            "Rescue starts in assigned state",
            rescue.status == "ASSIGNED",
        )

        initial_revision = rescue.revision

        history_count = db.query(
            History
        ).filter_by(
            dispatch_id=rescue_id
        ).count()

        member = db.query(
            Membership
        ).filter_by(
            hospital_id=rescue.hospital_id,
            user_id=rescue.driver_user_id,
        ).one()

        assigned = db.get(
            Assignment,
            rescue.ambulance_id,
        )

        action_time = max(

            datetime.now(
                timezone.utc
            ).replace(tzinfo=None),

            rescue.assigned_at,

            member.updated_at,

            assigned.assigned_at,

        ).replace(microsecond=0) + timedelta(seconds=10)

        gps = db.get(
            Latest,
            rescue.ambulance_id,
        )

        gps.latitude = 21.1458
        gps.longitude = 79.0882
        gps.accuracy_m = 8
        gps.is_mock = False

        gps.captured_at = action_time
        gps.received_at = action_time

        gps.assignment_started_at = (
            assigned.assigned_at
        )

        gps.sequence_number += 1

        rescue.victim_latitude = 21.1558
        rescue.victim_longitude = 79.0882

        receiving = db.get(
            Hospital,
            rescue.receiving_hospital_id,
        )

        receiving.latitude = 21.1700
        receiving.longitude = 79.1000

        db.commit()


    from unittest.mock import patch, AsyncMock

    from app.services import ambulance_lifecycle_store

    action_path = (
        f"/api/users/driver/dispatches/"
        f"{rescue_id}/actions"
    )

    def action_request(
        action,
        revision,
        auth=other_login,
        at=action_time,
        **extra,
    ):

        with patch.object(
            ambulance_lifecycle_store,
            "utc_now",
            return_value=at,
        ):

            return req(
                "POST",
                action_path,
                auth,
                {
                    "action": action,
                    "expected_revision": revision,
                    **extra,
                },
            )

    revision = initial_revision


    import json

    previous_checks = len(passed)

    problem_path = (
        f"/api/users/driver/dispatches/"
        f"{rescue_id}/report-problem"
    )

    def report(
        auth=other_login,
        problem="BREAKDOWN",
        expected=None,
        details="Engine failure",
        **extra,
    ):

        if expected is None:

            expected = revision

        with patch.object(
            ambulance_lifecycle_store,
            "utc_now",
            return_value=action_time,
        ):

            return req(

                "POST",

                problem_path,

                auth,

                {
                    "problem_type": problem,
                    "expected_revision": expected,
                    "details": details,
                    **extra,
                },
            )

    check(
        "Unauthenticated problem reporting blocked",
        report(auth=None).status_code >= 400,
    )

    check(
        "Other driver cannot report this rescue",
        report(auth=u2).status_code == 404,
    )

    check(
        "Victim cannot report ambulance problem",
        report(auth=victim).status_code == 404,
    )

    check(
        "Hospital token blocked on driver endpoint",
        report(auth=h1).status_code >= 400,
    )

    check(
        "Unsupported problem type blocked",
        report(problem="UNKNOWN").status_code == 422,
    )

    check(
        "Oversized problem details blocked",
        report(details="x" * 501).status_code == 422,
    )

    check(
        "Injected ambulance identity blocked",
        report(ambulance_id=999).status_code == 422,
    )

    check(
        "Incorrect rescue revision blocked",
        report(expected=revision+1).status_code == 409,
    )

    with patch.object(
        ambulance_tracking,
        "schedule_routing",
        AsyncMock(),
    ):

        accepted = action_request(
            "ACCEPT_RESCUE",
            revision,
        )

    check(
        "Rescue accepted before breakdown",
        accepted.status_code == 200,
    )

    revision += 1

    response = report()

    check(
        "Assigned driver can report breakdown",
        response.status_code == 200,
    )

    result = data(response)

    check(
        "Rescue enters assistance-required state",
        result["status"] == "ASSISTANCE_REQUIRED",
    )

    check(
        "Problem report increments rescue revision",
        result["revision"] == revision + 1,
    )

    check(
        "Replacement requirement returned",
        result["replacement_required"] is True,
    )

    check(
        "Problem reporting does not release reservation",
        result["reservation_released"] is False,
    )

    check(
        "Initial problem report is not replay",
        result["replayed"] is False,
    )

    duplicate = report()

    check(
        "Duplicate problem report safely replayed",
        duplicate.status_code == 200
        and data(duplicate)["replayed"] is True,
    )

    check(
        "Conflicting problem report rejected",
        report(
            problem="AMBULANCE_ACCIDENT"
        ).status_code == 409,
    )

    revision += 1

    check(
        "Normal rescue arrival blocked during assistance",
        action_request(
            "ARRIVE_AT_VICTIM",
            revision,
        ).status_code == 409,
    )

    check(
        "Patient pickup blocked during assistance",
        action_request(
            "PICK_UP_PATIENT",
            revision,
        ).status_code == 409,
    )

    nav = navigation(other_login)

    check(
        "Driver can still retrieve rescue information",
        nav.status_code == 200,
    )

    check(
        "Normal navigation suspended",
        data(nav)["navigation_leg"] is None
        and data(nav)["route_available"] is False,
    )

    with factory() as db:

        rescue = db.get(
            Dispatch,
            rescue_id,
        )

        check(
            "Assistance status persisted",
            rescue.status == "ASSISTANCE_REQUIRED",
        )

        check(
            "Original rescue not completed",
            rescue.completed_at is None,
        )

        check(
            "Original rescue not cancelled",
            rescue.cancelled_at is None,
        )

        check(
            "Original ambulance remains reserved",
            db.get(
                Reservation,
                rescue_id,
            ) is not None,
        )

        history = db.query(
            History
        ).filter_by(
            dispatch_id=rescue_id,
            revision=revision,
        ).one()

        recorded = json.loads(
            history.reason
        )

        check(
            "Correct problem type recorded",
            recorded["problem_type"] == "BREAKDOWN",
        )

        check(
            "Previous rescue phase preserved",
            recorded["previous_rescue_status"]
            == "EN_ROUTE_TO_VICTIM",
        )

        check(
            "Patient pickup state preserved",
            recorded["patient_already_picked_up"] is False,
        )

        check(
            "Problem details persisted",
            recorded["details"] == "Engine failure",
        )

        check(
            "Duplicate reports create no duplicate history",
            db.query(History).filter_by(
                dispatch_id=rescue_id,
                new_status="ASSISTANCE_REQUIRED",
            ).count() == 1,
        )


    import os

    from uuid import uuid4

    from datetime import datetime, timezone, timedelta

    from concurrent.futures import ThreadPoolExecutor

    from threading import Barrier

    from app.models import (
        User,
        Ambulance,
        Accident,
        HospitalEmergencyAlert,
        AmbulanceDriverAssignment as Assignment,
        HospitalDriverMembership as Membership,
        AmbulanceLatestLocation as Latest,
        AmbulanceDispatch as Dispatch,
        AmbulanceActiveReservation as Reservation,
        AmbulanceStatusHistory as History,
    )

    previous_checks = len(passed)

    with factory() as db:

        original_rescue = db.get(
            Dispatch,
            rescue_id,
        )

        assert original_rescue is not None

        assert original_rescue.status == (
            "ASSISTANCE_REQUIRED"
        )

        assert original_rescue.picked_up_at is None

        original_revision = original_rescue.revision

        original_ambulance_id = (
            original_rescue.ambulance_id
        )

        original_driver_id = (
            original_rescue.driver_user_id
        )

        hospital_id = original_rescue.hospital_id

        incident_id = original_rescue.accident_id

        alert_id = original_rescue.alert_id

        alert = db.get(
            HospitalEmergencyAlert,
            alert_id,
        )

        accident = db.get(
            Accident,
            incident_id,
        )

        alert.status = "DISPATCHED"

        accident.status = "ambulance_dispatched"

        old_ambulance = db.get(
            Ambulance,
            original_ambulance_id,
        )

        alert.ambulance_number = (
            old_ambulance.registration_number
        )

        old_member = db.query(
            Membership
        ).filter_by(
            hospital_id=hospital_id,
            user_id=original_driver_id,
        ).one()

        assert old_member.duty_status == "ON_DUTY"

        from app.models import Vehicle

        victim_user_id = db.get(
            Vehicle,
            db.get(Accident, incident_id).vehicle_id,
        ).user_id

        candidate_driver = (
            db.query(User)
            .filter(
                User.id != original_driver_id,
                User.id != victim_user_id,
                User.is_active == True,
                ~User.id.in_(
                    db.query(
                        Assignment.driver_user_id
                    )
                ),
            )
            .first()
        )

        if candidate_driver is None:

            bind = db.get_bind()

            assert bind.dialect.name == "mysql"

            assert bind.url.host in (
                "127.0.0.1",
                "localhost",
            )

            assert bind.url.database.startswith("agtest_")

            candidate_driver = User(
                full_name="Isolated Replacement Driver",
                email="replacement901@example.org",
                phone_number="0000000901",
                password_hash="test-only",
                is_active=True,
            )

            db.add(candidate_driver)

            db.flush()

            print("PASS: Dedicated replacement driver created")

        assert candidate_driver is not None


        candidate_driver_id = candidate_driver.id

        assert candidate_driver_id != victim_user_id

        print("Original driver ID:", original_driver_id)
        print("Victim user ID:", victim_user_id)
        print("Replacement driver ID:", candidate_driver_id)


        generation = (
            datetime.now(timezone.utc)
            .replace(tzinfo=None, microsecond=0)
            - timedelta(minutes=2)
        )

        member = db.query(
            Membership
        ).filter_by(
            hospital_id=hospital_id,
            user_id=candidate_driver_id,
        ).first()

        if member is None:

            member = Membership(
                hospital_id=hospital_id,
                user_id=candidate_driver_id,
                status="ACCEPTED",
                duty_status="ON_DUTY",
                accepted_at=generation,
                created_at=generation,
                updated_at=generation,
            )

            db.add(member)

        else:

            member.status = "ACCEPTED"

            member.duty_status = "ON_DUTY"

            member.accepted_at = generation

            member.updated_at = generation

        db.flush()

        candidate = Ambulance(
            hospital_id=hospital_id,
            registration_number="TEST REPLACEMENT 901",
            registration_key="TESTREPLACEMENT901",
            display_name="Replacement test ambulance",
            ambulance_type="BLS",
            fleet_status="OPERATIONAL",
            is_active=True,
        )

        db.add(candidate)

        db.flush()

        candidate_id = candidate.id

        db.add(
            Assignment(
                ambulance_id=candidate_id,
                hospital_id=hospital_id,
                driver_user_id=candidate_driver_id,
                assigned_at=generation,
            )
        )

        unassigned = Ambulance(
            hospital_id=hospital_id,
            registration_number="TEST UNASSIGNED 902",
            registration_key="TESTUNASSIGNED902",
            display_name="Unassigned test ambulance",
            ambulance_type="BLS",
            fleet_status="OPERATIONAL",
            is_active=True,
        )

        db.add(unassigned)

        db.flush()

        unassigned_id = unassigned.id

        db.commit()

    replacement_path = (
        f"/api/hospitals/dispatches/"
        f"{rescue_id}/replace-before-pickup"
    )

    os.environ[
        "AMBULANCE_ENABLE_REGISTERED_DISPATCH"
    ] = "true"

    os.environ[
        "AMBULANCE_ENABLE_REPLACEMENT"
    ] = "false"

    def replace(
        auth=h1,
        ambulance_id=candidate_id,
        expected_revision=original_revision,
        request_id=None,
        **extra,
    ):

        return req(
            "POST",
            replacement_path,
            auth,
            {
                "ambulance_id": ambulance_id,
                "expected_revision": expected_revision,
                "request_id": request_id or str(uuid4()),
                **extra,
            },
        )

    def assert_original_preserved():

        with factory() as db:

            rescue = db.get(
                Dispatch,
                rescue_id,
            )

            reservation = db.get(
                Reservation,
                rescue_id,
            )

            assert rescue.status == (
                "ASSISTANCE_REQUIRED"
            )

            assert rescue.revision == original_revision

            assert reservation is not None

            assert reservation.ambulance_id == (
                original_ambulance_id
            )

            assert db.query(Dispatch).filter_by(
                replaced_dispatch_id=rescue_id
            ).count() == 0

    response = replace()

    check(
        "Replacement disabled by default",
        response.status_code == 503,
    )

    assert_original_preserved()

    os.environ[
        "AMBULANCE_ENABLE_REPLACEMENT"
    ] = "true"

    check(
        "Unauthenticated replacement blocked",
        replace(auth=None).status_code >= 400,
    )

    check(
        "Driver cannot replace ambulance",
        replace(auth=other_login).status_code >= 400,
    )

    check(
        "Victim cannot replace ambulance",
        replace(auth=victim).status_code >= 400,
    )

    check(
        "Incorrect revision blocked",
        replace(
            expected_revision=original_revision + 1
        ).status_code == 409,
    )

    check(
        "Same ambulance blocked",
        replace(
            ambulance_id=original_ambulance_id
        ).status_code == 409,
    )

    check(
        "Unassigned replacement blocked",
        replace(
            ambulance_id=unassigned_id
        ).status_code == 409,
    )

    check(
        "Injected driver identity blocked",
        replace(
            driver_user_id=999999
        ).status_code == 422,
    )

    check(
        "Replacement without GPS blocked",
        replace().status_code == 409,
    )

    assert_original_preserved()

    check(
        "Rejected requests preserve original rescue",
        True,
    )

    with factory() as db:

        original_rescue = db.get(
            Dispatch,
            rescue_id,
        )

        original_rescue.picked_up_at = (
            datetime.now(timezone.utc)
            .replace(tzinfo=None)
        )

        db.commit()

    check(
        "Post-pickup replacement blocked",
        replace().status_code == 409,
    )

    with factory() as db:

        original_rescue = db.get(
            Dispatch,
            rescue_id,
        )

        original_rescue.picked_up_at = None

        db.commit()

    assert_original_preserved()

    with factory() as db:

        assignment = db.get(
            Assignment,
            candidate_id,
        )

        fresh = datetime.now(
            timezone.utc
        ).replace(tzinfo=None, microsecond=0)

        latest = Latest(
            ambulance_id=candidate_id,
            driver_user_id=candidate_driver_id,
            dispatch_id=None,
            tracking_session_id=str(uuid4()),
            sequence_number=1,
            latitude=21.1458,
            longitude=79.0882,
            accuracy_m=8.0,
            speed_mps=0,
            bearing_deg=None,
            altitude_m=None,
            is_mock=False,
            captured_at=fresh,
            received_at=fresh,
            assignment_started_at=assignment.assigned_at,
        )

        db.add(latest)

        db.commit()


    # Inject a failure after the old reservation
    # has been deleted and flushed, but before
    # the replacement reservation can be inserted.

    from sqlalchemy.orm import Session

    from sqlalchemy.exc import IntegrityError

    from unittest.mock import patch

    original_add = Session.add

    injected_failures = []

    failed_request_id = str(uuid4())

    with factory() as db:

        original_history_count = db.query(
            History
        ).filter_by(
            dispatch_id=rescue_id
        ).count()

        original_alert_number = db.get(
            HospitalEmergencyAlert,
            alert_id,
        ).ambulance_number

    def fail_reservation_insert(
        session,
        instance,
        *args,
        **kwargs,
    ):

        if (
            isinstance(instance, Reservation)
            and instance.accident_id == incident_id
            and instance.ambulance_id == candidate_id
        ):

            assert session.get(
                Reservation,
                rescue_id,
            ) is None, (
                "Failure must occur after deletion "
                "of original reservation"
            )

            injected_failures.append(True)

            raise IntegrityError(
                "Injected replacement reservation failure",
                {},
                RuntimeError(
                    "Isolated rollback test"
                ),
            )

        return original_add(
            session,
            instance,
            *args,
            **kwargs,
        )

    with patch.object(
        Session,
        "add",
        fail_reservation_insert,
    ):

        failed = replace(
            request_id=failed_request_id,
        )

    check(
        "Mid-transaction failure actually injected",
        len(injected_failures) == 1,
    )

    check(
        "Replacement transaction failure rejected",
        failed.status_code == 409,
    )

    assert_original_preserved()

    check(
        "Original reservation restored after rollback",
        True,
    )

    with factory() as db:

        old = db.get(
            Dispatch,
            rescue_id,
        )

        old_ambulance = db.get(
            Ambulance,
            original_ambulance_id,
        )

        old_membership = db.query(
            Membership
        ).filter_by(
            hospital_id=hospital_id,
            user_id=original_driver_id,
        ).one()

        alert = db.get(
            HospitalEmergencyAlert,
            alert_id,
        )

        accident = db.get(
            Accident,
            incident_id,
        )

        check(
            "Original rescue status restored",
            old.status == "ASSISTANCE_REQUIRED",
        )

        check(
            "Original rescue revision restored",
            old.revision == original_revision,
        )

        check(
            "Original ambulance status restored",
            old_ambulance.fleet_status == "OPERATIONAL",
        )

        check(
            "Original driver duty restored",
            old_membership.duty_status == "ON_DUTY",
        )

        check(
            "Original history preserved after rollback",
            db.query(History).filter_by(
                dispatch_id=rescue_id
            ).count() == original_history_count,
        )

        check(
            "No orphan replacement dispatch",
            db.query(Dispatch).filter_by(
                request_id=failed_request_id
            ).count() == 0,
        )

        check(
            "No replacement reservation persisted",
            db.query(Reservation).filter_by(
                ambulance_id=candidate_id
            ).count() == 0,
        )

        check(
            "Original hospital alert preserved",
            alert.status == "DISPATCHED"
            and alert.ambulance_number == (
                original_alert_number
            ),
        )

        check(
            "Accident status preserved after rollback",
            accident.status == "ambulance_dispatched",
        )

        check(
            "Exactly one original reservation remains",
            db.query(Reservation).filter_by(
                accident_id=incident_id
            ).count() == 1,
        )

    print("MID-TRANSACTION ROLLBACK: PASS")

    # Refresh only the isolated test GPS timestamps
    # before the existing concurrency test.

    with factory() as db:

        latest = db.get(
            Latest,
            candidate_id,
        )

        fresh = datetime.now(
            timezone.utc
        ).replace(
            tzinfo=None,
            microsecond=0,
        )

        latest.captured_at = fresh

        latest.received_at = fresh

        latest.sequence_number += 1

        db.commit()



    from sqlalchemy import inspect, text

    from app.models.ambulance_transfer import (
        AmbulancePatientTransfer as Transfer,
        AmbulanceTransferReservation as TransferReservation,
    )

    from app.services.ambulance_resource_guard import (
        lock_resource_rows,
        resource_conflicts,
        resource_is_busy,
        transfer_resource_is_busy,
        active_transfer_for_dispatch,
        active_transfer_for_driver,
        validate_transfer_reservation,
    )

    from app.services.ambulance_readiness import (
        evaluate_readiness,
    )

    # Existing private MySQL fixture is reused.
    # Never connect to an external database here.

    with factory() as db:

        bind = db.get_bind()

        assert bind.dialect.name == "mysql"

        assert bind.url.database.startswith(
            "agtest_"
        ), "Unsafe database identity"

        assert bind.url.host in (
            "localhost",
            "127.0.0.1",
        ), "Database must be local"

        inspector = inspect(bind)

        existing_tables = set(
            inspector.get_table_names()
        )

        transfer_tables = {
            "ambulance_patient_transfers",
            "ambulance_transfer_reservations",
        }

        if not transfer_tables.issubset(
            existing_tables
        ):

            assert not (
                transfer_tables & existing_tables
            ), "Partial transfer schema detected"

            statements = [
                item.strip()
                for item in "-- AccidentGuard patient transfer schema.\n-- DRAFT MIGRATION: do not apply to production yet.\n-- Requires unified reservation checks before activation.\n\nCREATE TABLE ambulance_patient_transfers (\n    id INT NOT NULL AUTO_INCREMENT,\n    original_dispatch_id INT NOT NULL,\n    hospital_id INT NOT NULL,\n    replacement_ambulance_id INT NOT NULL,\n    replacement_driver_user_id INT NOT NULL,\n    replacement_dispatch_id INT NULL,\n    request_id VARCHAR(36) NOT NULL,\n    status VARCHAR(40) NOT NULL DEFAULT 'ASSIGNED',\n    revision INT NOT NULL DEFAULT 1,\n    original_dispatch_revision INT NOT NULL,\n    transfer_latitude DOUBLE NOT NULL,\n    transfer_longitude DOUBLE NOT NULL,\n    transfer_accuracy_m FLOAT NULL,\n    transfer_location_at DATETIME NULL,\n    location_source VARCHAR(40) NOT NULL,\n    assigned_at DATETIME NOT NULL,\n    accepted_at DATETIME NULL,\n    departed_at DATETIME NULL,\n    arrived_at DATETIME NULL,\n    patient_received_at DATETIME NULL,\n    confirmed_by_hospital_at DATETIME NULL,\n    completed_at DATETIME NULL,\n    cancelled_at DATETIME NULL,\n    cancellation_reason VARCHAR(500) NULL,\n    updated_at DATETIME NOT NULL,\n\n    PRIMARY KEY (id),\n\n    UNIQUE KEY uq_transfer_request (request_id),\n\n    UNIQUE KEY uq_transfer_replacement_dispatch (\n        replacement_dispatch_id\n    ),\n\n    UNIQUE KEY uq_transfer_identity (\n        id,\n        original_dispatch_id,\n        replacement_ambulance_id,\n        replacement_driver_user_id\n    ),\n\n    KEY ix_transfer_original (\n        original_dispatch_id\n    ),\n\n    KEY ix_transfer_hospital_status (\n        hospital_id,\n        status\n    ),\n\n    CONSTRAINT fk_transfer_original_dispatch\n        FOREIGN KEY (original_dispatch_id)\n        REFERENCES ambulance_dispatches(id)\n        ON DELETE RESTRICT,\n\n    CONSTRAINT fk_transfer_new_dispatch\n        FOREIGN KEY (replacement_dispatch_id)\n        REFERENCES ambulance_dispatches(id)\n        ON DELETE RESTRICT,\n\n    CONSTRAINT fk_transfer_hospital\n        FOREIGN KEY (hospital_id)\n        REFERENCES hospitals(id)\n        ON DELETE RESTRICT,\n\n    CONSTRAINT fk_transfer_driver\n        FOREIGN KEY (replacement_driver_user_id)\n        REFERENCES users(id)\n        ON DELETE RESTRICT,\n\n    CONSTRAINT fk_transfer_ambulance_hospital\n        FOREIGN KEY (\n            replacement_ambulance_id,\n            hospital_id\n        )\n        REFERENCES ambulances(id, hospital_id)\n        ON DELETE RESTRICT,\n\n    CONSTRAINT fk_transfer_driver_membership\n        FOREIGN KEY (\n            hospital_id,\n            replacement_driver_user_id\n        )\n        REFERENCES hospital_driver_memberships(\n            hospital_id,\n            user_id\n        )\n        ON DELETE RESTRICT\n\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;\n\n\nCREATE TABLE ambulance_transfer_reservations (\n    transfer_id INT NOT NULL,\n    original_dispatch_id INT NOT NULL,\n    ambulance_id INT NOT NULL,\n    driver_user_id INT NOT NULL,\n    reserved_at DATETIME NOT NULL,\n\n    PRIMARY KEY (transfer_id),\n\n    UNIQUE KEY uq_transfer_reservation_original (\n        original_dispatch_id\n    ),\n\n    UNIQUE KEY uq_transfer_reservation_ambulance (\n        ambulance_id\n    ),\n\n    UNIQUE KEY uq_transfer_reservation_driver (\n        driver_user_id\n    ),\n\n    CONSTRAINT fk_transfer_reservation_identity\n        FOREIGN KEY (\n            transfer_id,\n            original_dispatch_id,\n            ambulance_id,\n            driver_user_id\n        )\n        REFERENCES ambulance_patient_transfers (\n            id,\n            original_dispatch_id,\n            replacement_ambulance_id,\n            replacement_driver_user_id\n        )\n        ON DELETE RESTRICT\n\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;\n".split(";")
                if item.strip()
            ]

            for statement in statements:

                db.execute(
                    text(statement)
                )

            db.commit()

        inspector = inspect(bind)

        check(
            "Both transfer schema tables available",
            transfer_tables.issubset(
                set(
                    inspector.get_table_names()
                )
            ),
        )

        foreign_keys = inspector.get_foreign_keys(
            "ambulance_transfer_reservations"
        )

        check(
            "Transfer composite identity foreign key exists",
            any(
                len(
                    item["constrained_columns"]
                ) == 4
                and item["referred_table"]
                    == "ambulance_patient_transfers"
                for item in foreign_keys
            ),
        )

    os.environ[
        "AMBULANCE_TRANSFER_SCHEMA_READY"
    ] = "true"

    with factory() as db:

        conflicts = resource_conflicts(
            db,
            ambulance_id=original_ambulance_id,
            driver_user_id=original_driver_id,
        )

        check(
            "Original normal reservation detected",
            len(conflicts) == 1
            and conflicts[0].reservation_type
                == "DISPATCH"
            and conflicts[0].reservation_id
                == rescue_id,
        )

        check(
            "Original ambulance marked busy",
            resource_is_busy(
                db,
                ambulance_id=original_ambulance_id,
            ),
        )

        check(
            "Original driver marked busy",
            resource_is_busy(
                db,
                driver_user_id=original_driver_id,
            ),
        )

        check(
            "Unused candidate ambulance available",
            not resource_is_busy(
                db,
                ambulance_id=candidate_id,
            ),
        )

        check(
            "Unused candidate driver available",
            not resource_is_busy(
                db,
                driver_user_id=candidate_driver_id,
            ),
        )

        resources = lock_resource_rows(
            db,
            hospital_ids=[hospital_id],
            ambulance_ids=[candidate_id],
            driver_user_ids=[candidate_driver_id],
        )

        check(
            "Common resource lock resolves ambulance",
            resources["ambulances"][
                candidate_id
            ].id == candidate_id,
        )

        check(
            "Common resource lock resolves driver",
            resources["drivers"][
                candidate_driver_id
            ].id == candidate_driver_id,
        )

        check(
            "Common resource lock resolves assignment",
            resources["assignments"][
                candidate_id
            ].driver_user_id == candidate_driver_id,
        )

        check(
            "Common resource lock resolves membership",
            resources["memberships"][
                (hospital_id, candidate_driver_id)
            ].status == "ACCEPTED",
        )

        db.rollback()

    # Synthetic reservation fixture.
    # This tests the resource guard, not the
    # future clinical patient-transfer API.

    with factory() as db:

        parent = db.query(
            Accident
        ).filter_by(
            id=incident_id
        ).with_for_update().one()

        resources = lock_resource_rows(
            db,
            hospital_ids=[hospital_id],
            ambulance_ids=[candidate_id],
            driver_user_ids=[candidate_driver_id],
        )

        assert not resource_is_busy(
            db,
            ambulance_id=candidate_id,
            driver_user_id=candidate_driver_id,
        )

        now = datetime.now(
            timezone.utc
        ).replace(
            tzinfo=None,
            microsecond=0,
        )

        transfer = Transfer(
            original_dispatch_id=rescue_id,
            hospital_id=hospital_id,
            replacement_ambulance_id=candidate_id,
            replacement_driver_user_id=candidate_driver_id,
            request_id=str(uuid4()),
            status="ASSIGNED",
            revision=1,
            original_dispatch_revision=original_revision,
            transfer_latitude=21.1458,
            transfer_longitude=79.0882,
            transfer_accuracy_m=8.0,
            transfer_location_at=now,
            location_source="ISOLATED_TEST",
            assigned_at=now,
            updated_at=now,
        )

        db.add(transfer)

        db.flush()

        transfer_id = transfer.id

        reservation = TransferReservation(
            transfer_id=transfer_id,
            original_dispatch_id=rescue_id,
            ambulance_id=candidate_id,
            driver_user_id=candidate_driver_id,
            reserved_at=now,
        )

        db.add(reservation)

        db.flush()

        check(
            "Transfer reservation identity valid",
            validate_transfer_reservation(
                transfer,
                reservation,
            ),
        )

        db.commit()

    with factory() as db:

        conflicts = resource_conflicts(
            db,
            ambulance_id=candidate_id,
            driver_user_id=candidate_driver_id,
        )

        check(
            "Transfer reservation detected",
            len(conflicts) == 1
            and conflicts[0].reservation_type
                == "TRANSFER"
            and conflicts[0].reservation_id
                == transfer_id,
        )

        check(
            "Transfer-reserved ambulance marked busy",
            resource_is_busy(
                db,
                ambulance_id=candidate_id,
            ),
        )

        check(
            "Transfer-reserved driver marked busy",
            resource_is_busy(
                db,
                driver_user_id=candidate_driver_id,
            ),
        )

        check(
            "Compatibility guard detects reserved ambulance",
            transfer_resource_is_busy(
                db,
                ambulance_id=candidate_id,
            ),
        )

        check(
            "Compatibility guard detects reserved driver",
            transfer_resource_is_busy(
                db,
                driver_user_id=candidate_driver_id,
            ),
        )

        found = active_transfer_for_dispatch(
            db,
            rescue_id,
        )

        check(
            "Transfer discoverable by original rescue",
            found is not None
            and found.transfer_id == transfer_id,
        )

        found = active_transfer_for_driver(
            db,
            candidate_driver_id,
        )

        check(
            "Transfer discoverable by replacement driver",
            found is not None
            and found.transfer_id == transfer_id,
        )

        ambulance = db.get(
            Ambulance,
            candidate_id,
        )

        driver = db.get(
            User,
            candidate_driver_id,
        )

        readiness = evaluate_readiness(
            db,
            ambulance,
            driver,
        )

        check(
            "Transfer reservation blocks GPS dispatch readiness",
            readiness["ready"] is False
            and readiness["reason"]
                == "TRANSFER_RESOURCE_BUSY",
        )

        db.rollback()

    # Exercise the actual existing replacement API
    # against the synthetic transfer reservation.

    response = replace()

    check(
        "Replacement API rejects transfer-reserved ambulance",
        response.status_code == 409,
    )

    check(
        "Replacement returns correct conflict reason",
        response.json()["error"]["code"]
            == "TRANSFER_RESOURCE_BUSY",
    )

    assert_original_preserved()

    check(
        "Blocked replacement preserves original rescue",
        True,
    )

    with factory() as db:

        check(
            "Transfer reservation remains intact",
            db.get(
                TransferReservation,
                transfer_id,
            ) is not None,
        )

        check(
            "Candidate has no normal reservation",
            db.query(
                Reservation
            ).filter_by(
                ambulance_id=candidate_id,
            ).count() == 0,
        )

        transfer = db.get(
            Transfer,
            transfer_id,
        )

        reservation = db.get(
            TransferReservation,
            transfer_id,
        )

        # Clean up synthetic reservation before
        # executing the existing replacement tests.

        transfer.status = "CANCELLED"

        transfer.revision += 1

        transfer.cancelled_at = datetime.now(
            timezone.utc
        ).replace(
            tzinfo=None
        )

        transfer.cancellation_reason = (
            "Isolated guard test completed"
        )

        check(
            "Cancelled transfer cannot authorize reservation",
            not validate_transfer_reservation(
                transfer,
                reservation,
            ),
        )

        db.delete(reservation)

        db.commit()

    with factory() as db:

        check(
            "Candidate ambulance released after cancellation",
            not resource_is_busy(
                db,
                ambulance_id=candidate_id,
            ),
        )

        check(
            "Candidate driver released after cancellation",
            not resource_is_busy(
                db,
                driver_user_id=candidate_driver_id,
            ),
        )

        check(
            "Cancelled transfer history retained",
            db.get(
                Transfer,
                transfer_id,
            ).status == "CANCELLED",
        )

        check(
            "Original rescue remains reserved",
            resource_is_busy(
                db,
                ambulance_id=original_ambulance_id,
            ),
        )

        latest = db.get(
            Latest,
            candidate_id,
        )

        fresh = datetime.now(
            timezone.utc
        ).replace(
            tzinfo=None,
            microsecond=0,
        )

        latest.captured_at = fresh

        latest.received_at = fresh

        latest.sequence_number += 1

        db.commit()

    print("TRANSFER SCHEMA AND RESOURCE GUARD: PASS")

    # Continue the existing concurrent replacement test
    # with transfer protection still enabled.



    previous_transfer_checks = len(passed)

    transfer_path = (
        f"/api/hospitals/dispatches/"
        f"{rescue_id}/assign-transfer"
    )

    os.environ[
        "AMBULANCE_TRANSFER_SCHEMA_READY"
    ] = "true"

    os.environ[
        "AMBULANCE_ENABLE_REGISTERED_DISPATCH"
    ] = "true"

    os.environ[
        "AMBULANCE_ENABLE_PATIENT_TRANSFER"
    ] = "false"

    def assign_transfer(
        auth=h1,
        ambulance_id=candidate_id,
        expected_revision=original_revision,
        request_id=None,
        **extra,
    ):

        return req(
            "POST",
            transfer_path,
            auth,
            {
                "ambulance_id": ambulance_id,
                "expected_revision": expected_revision,
                "request_id": request_id or str(uuid4()),
                **extra,
            },
        )

    def refresh_test_gps():

        with factory() as db:

            now = datetime.now(
                timezone.utc
            ).replace(tzinfo=None, microsecond=0)

            for ambulance_id in (
                original_ambulance_id,
                candidate_id,
            ):

                latest = db.get(
                    Latest,
                    ambulance_id,
                )

                assert latest is not None

                latest.captured_at = now

                latest.received_at = now

                latest.accuracy_m = 8.0

                latest.is_mock = False

                latest.sequence_number += 1

            db.commit()

    def no_active_transfer():

        with factory() as db:

            assert db.query(
                TransferReservation
            ).filter_by(
                original_dispatch_id=rescue_id
            ).count() == 0

            assert db.get(
                Reservation,
                rescue_id,
            ) is not None

    check(
        "Patient transfer disabled by default",
        assign_transfer().status_code == 503,
    )

    os.environ[
        "AMBULANCE_ENABLE_PATIENT_TRANSFER"
    ] = "true"

    check(
        "Unauthenticated transfer blocked",
        assign_transfer(auth=None).status_code >= 400,
    )

    check(
        "Driver cannot assign patient transfer",
        assign_transfer(
            auth=other_login
        ).status_code >= 400,
    )

    check(
        "Victim cannot assign patient transfer",
        assign_transfer(
            auth=victim
        ).status_code >= 400,
    )

    check(
        "Transfer before patient pickup blocked",
        assign_transfer().status_code == 409,
    )

    no_active_transfer()

    # Simulate a patient who has already been picked up.
    # These changes occur ONLY in the isolated database.

    with factory() as db:

        rescue = db.get(
            Dispatch,
            rescue_id,
        )

        now = datetime.now(
            timezone.utc
        ).replace(tzinfo=None, microsecond=0)

        rescue.accepted_at = (
            now - timedelta(minutes=3)
        )

        rescue.victim_arrived_at = (
            now - timedelta(minutes=2)
        )

        rescue.picked_up_at = (
            now - timedelta(minutes=1)
        )

        rescue.status = "ASSISTANCE_REQUIRED"

        assert rescue.revision == original_revision

        latest = db.get(
            Latest,
            original_ambulance_id,
        )

        latest.dispatch_id = rescue_id

        latest.latitude = 21.1558

        latest.longitude = 79.0982

        db.commit()

    refresh_test_gps()

    check(
        "Incorrect transfer revision blocked",
        assign_transfer(
            expected_revision=original_revision + 1
        ).status_code == 409,
    )

    check(
        "Original ambulance cannot replace itself",
        assign_transfer(
            ambulance_id=original_ambulance_id
        ).status_code == 409,
    )

    check(
        "Unassigned transfer ambulance blocked",
        assign_transfer(
            ambulance_id=unassigned_id
        ).status_code == 409,
    )

    check(
        "Injected transfer coordinates blocked",
        assign_transfer(
            transfer_latitude=0.0
        ).status_code == 422,
    )

    with factory() as db:

        latest = db.get(
            Latest,
            original_ambulance_id,
        )

        latest.captured_at = (
            datetime.now(timezone.utc)
            .replace(tzinfo=None)
            - timedelta(seconds=90)
        )

        db.commit()

    response = assign_transfer()

    check(
        "Stale original ambulance GPS blocked",
        response.status_code == 409
        and response.json()["error"]["code"]
            == "TRANSFER_LOCATION_STALE",
    )

    refresh_test_gps()

    with factory() as db:

        latest = db.get(
            Latest,
            candidate_id,
        )

        latest.captured_at = (
            datetime.now(timezone.utc)
            .replace(tzinfo=None)
            - timedelta(seconds=90)
        )

        db.commit()

    response = assign_transfer()

    check(
        "Stale replacement GPS blocked",
        response.status_code == 409
        and response.json()["error"]["code"]
            == "GPS_NOT_READY",
    )

    no_active_transfer()

    refresh_test_gps()

    # Create an independent pending accident for
    # normal dispatch versus transfer competition.

    with factory() as db:

        parent = db.get(
            Accident,
            incident_id,
        )

        competing_accident = Accident(
            vehicle_id=parent.vehicle_id,
            date_str="isolated-transfer-test",
            time_str="test",
            latitude=21.1458,
            longitude=79.0882,
            status="emergency_sent",
        )

        db.add(competing_accident)

        db.flush()

        competing_accident_id = (
            competing_accident.id
        )

        competing_alert = HospitalEmergencyAlert(
            hospital_id=hospital_id,
            accident_id=competing_accident_id,
            damage_severity="Test",
            status="PENDING",
        )

        db.add(competing_alert)

        db.flush()

        competing_alert_id = competing_alert.id

        db.commit()

    normal_dispatch_path = (
        f"/api/hospitals/alerts/"
        f"{competing_alert_id}/dispatch-registered"
    )

    def normal_dispatch():

        return req(
            "POST",
            normal_dispatch_path,
            h1,
            {
                "ambulance_id": candidate_id,
                "request_id": str(uuid4()),
            },
        )

    # Compete for exactly the same ambulance
    # from two independent accident workflows.

    refresh_test_gps()

    race_barrier = Barrier(2)

    cross_rid = str(uuid4())

    def compete_cross_type(kind):

        race_barrier.wait(timeout=30)

        if kind == "TRANSFER":

            return (
                kind,
                assign_transfer(
                    request_id=cross_rid,
                ),
            )

        return kind, normal_dispatch()

    with ThreadPoolExecutor(
        max_workers=2
    ) as pool:

        cross_results = list(
            pool.map(
                compete_cross_type,
                ["TRANSFER", "DISPATCH"],
            )
        )

    print(
        "Cross-type race results:",
        [
            (kind, response.status_code)
            for kind, response in cross_results
        ],
    )

    cross_winners = [
        (kind, response)
        for kind, response in cross_results
        if response.status_code == 201
    ]

    check(
        "Cross-type race allows only one allocation",
        len(cross_winners) == 1,
    )

    check(
        "Cross-type competing request rejected or retryable",
        all(
            response.status_code in (
                201, 409, 503
            )
            for _, response in cross_results
        ),
    )

    winning_type, winning_response = (
        cross_winners[0]
    )

    with factory() as db:

        normal_count = db.query(
            Reservation
        ).filter_by(
            ambulance_id=candidate_id
        ).count()

        transfer_count = db.query(
            TransferReservation
        ).filter_by(
            ambulance_id=candidate_id
        ).count()

        check(
            "No cross-table ambulance double reservation",
            normal_count + transfer_count == 1,
        )

        driver_normal_count = db.query(
            Reservation
        ).filter_by(
            driver_user_id=candidate_driver_id
        ).count()

        driver_transfer_count = db.query(
            TransferReservation
        ).filter_by(
            driver_user_id=candidate_driver_id
        ).count()

        check(
            "No cross-table driver double reservation",
            driver_normal_count
            + driver_transfer_count == 1,
        )

        check(
            "Original rescue survives cross-type race",
            db.get(
                Reservation,
                rescue_id,
            ) is not None,
        )

    # Clear the winning allocation ONLY inside the
    # private test fixture for the next race.
    # This is not production cancellation logic.

    with factory() as db:

        if winning_type == "DISPATCH":

            competing_dispatch_id = data(
                winning_response
            )["id"]

            row = db.get(
                Dispatch,
                competing_dispatch_id,
            )

            reservation = db.get(
                Reservation,
                competing_dispatch_id,
            )

            db.delete(reservation)

            row.status = "CANCELLED"

            row.cancelled_at = datetime.now(
                timezone.utc
            ).replace(tzinfo=None)

            db.get(
                HospitalEmergencyAlert,
                competing_alert_id,
            ).status = "REJECTED"

            db.get(
                Accident,
                competing_accident_id,
            ).status = "cancelled"

        else:

            completed_fixture_id = data(
                winning_response
            )["id"]

            row = db.get(
                Transfer,
                completed_fixture_id,
            )

            reservation = db.get(
                TransferReservation,
                completed_fixture_id,
            )

            db.delete(reservation)

            row.status = "CANCELLED"

            row.cancelled_at = datetime.now(
                timezone.utc
            ).replace(tzinfo=None)

            row.cancellation_reason = (
                "Isolated race fixture reset"
            )

        db.commit()

    with factory() as db:

        original_revision = db.get(
            Dispatch,
            rescue_id,
        ).revision

    refresh_test_gps()

    # Batch A. Readiness is advisory. All writes still revalidate under lock.
    fleet_path = "/api/hospitals/ambulances"
    def ready_ids():
        return {r["id"] for r in data(req("GET", fleet_path, h1)) if r["dispatch_ready"]}
    check("Eligible replacement visible", candidate_id in ready_ids())
    check("Changed crew requires reselection", assign_transfer(expected_revision=original_revision,
        expected_driver_user_id=original_driver_id).status_code == 409)
    provisional = data(assign_transfer(expected_revision=original_revision, expected_driver_user_id=candidate_driver_id))
    provisional_path = f"/api/hospitals/transfers/{provisional['id']}/cancel"
    cancel_body = {"expected_revision": 1, "reason": "Fixture cancellation"}
    check("Foreign hospital cancellation denied", req("POST", provisional_path, h2, cancel_body).status_code == 404)
    check("Cancellation succeeds before receipt", data(req("POST", provisional_path, h1, cancel_body))["status"] == "CANCELLED")
    check("Cancellation replay is safe", req("POST", provisional_path, h1, cancel_body).status_code == 200)
    with factory() as db:
        check("Only temporary hold released", db.get(Reservation, rescue_id) is not None and
              db.get(TransferReservation, provisional["id"]) is None)
        original_revision = db.get(Dispatch, rescue_id).revision
    refresh_test_gps()

    # Ten independent transfer assignments for
    # the same original rescue.

    workers = 10

    transfer_barrier = Barrier(workers)

    request_ids = [
        str(uuid4())
        for _ in range(workers)
    ]

    def compete_transfer(request_id):

        transfer_barrier.wait(timeout=30)

        return (
            request_id,
            assign_transfer(
                expected_revision=original_revision,
                request_id=request_id,
            ),
        )

    with ThreadPoolExecutor(
        max_workers=workers
    ) as pool:

        results = list(
            pool.map(
                compete_transfer,
                request_ids,
            )
        )

    print(
        "Concurrent transfer status codes:",
        [
            response.status_code
            for _, response in results
        ],
    )

    successes = [
        (rid, response)
        for rid, response in results
        if response.status_code == 201
    ]

    check(
        "Exactly one transfer assignment succeeds",
        len(successes) == 1,
    )

    check(
        "Competing transfer requests rejected or retryable",
        all(
            response.status_code in (
                201, 409, 503
            )
            for _, response in results
        ),
    )

    winning_request_id, winner = successes[0]

    result = data(winner)

    active_transfer_id = result["id"]

    check(
        "Transfer starts assigned",
        result["status"] == "ASSIGNED",
    )

    check(
        "Transfer links original dispatch",
        result["original_dispatch_id"] == rescue_id,
    )

    check(
        "Original GPS selected as transfer destination",
        abs(
            result["transfer_latitude"] - 21.1558
        ) < 0.00001
        and abs(
            result["transfer_longitude"] - 79.0982
        ) < 0.00001,
    )

    check(
        "Transfer GPS source recorded",
        result["location_source"]
            == "ORIGINAL_AMBULANCE_GPS",
    )

    check(
        "No premature replacement dispatch created",
        result["replacement_dispatch_id"] is None,
    )

    with factory() as db:

        old = db.get(
            Dispatch,
            rescue_id,
        )

        old_reservation = db.get(
            Reservation,
            rescue_id,
        )

        current_transfer = db.get(
            Transfer,
            active_transfer_id,
        )

        transfer_reservation = db.get(
            TransferReservation,
            active_transfer_id,
        )

        check(
            "Original rescue remains assistance-required",
            old.status == "ASSISTANCE_REQUIRED",
        )

        check(
            "Original patient pickup preserved",
            old.picked_up_at is not None,
        )

        check(
            "Original revision incremented",
            old.revision == original_revision + 1,
        )

        check(
            "Original ambulance reservation retained",
            old_reservation is not None
            and old_reservation.ambulance_id
                == original_ambulance_id,
        )

        check(
            "Replacement ambulance temporarily reserved",
            transfer_reservation is not None
            and transfer_reservation.ambulance_id
                == candidate_id,
        )

        check(
            "Replacement driver temporarily reserved",
            transfer_reservation.driver_user_id
                == candidate_driver_id,
        )

        check(
            "Transfer reservation identity valid",
            validate_transfer_reservation(
                current_transfer,
                transfer_reservation,
            ),
        )

        check(
            "Exactly one active patient transfer",
            db.query(
                TransferReservation
            ).filter_by(
                original_dispatch_id=rescue_id
            ).count() == 1,
        )

        check(
            "Replacement has no normal dispatch reservation",
            db.query(
                Reservation
            ).filter_by(
                ambulance_id=candidate_id
            ).count() == 0,
        )

        check(
            "Original driver remains on duty",
            db.query(Membership).filter_by(
                hospital_id=hospital_id,
                user_id=original_driver_id,
            ).one().duty_status == "ON_DUTY",
        )

        check(
            "Original accident reservation count remains one",
            db.query(Reservation).filter_by(
                accident_id=incident_id
            ).count() == 1,
        )

        check(
            "Transfer assignment audit history recorded",
            db.query(History).filter_by(
                dispatch_id=rescue_id,
                revision=old.revision,
                actor_type="HOSPITAL",
            ).count() == 1,
        )

    replay = assign_transfer(
        expected_revision=original_revision,
        request_id=winning_request_id,
    )

    check(
        "Duplicate transfer request safely replayed",
        replay.status_code == 200
        and data(replay)["id"]
            == active_transfer_id,
    )

    check(
        "Conflicting transfer UUID rejected",
        assign_transfer(
            ambulance_id=unassigned_id,
            expected_revision=original_revision,
            request_id=winning_request_id,
        ).status_code == 409,
    )

    check(
        "Second active transfer blocked",
        assign_transfer(
            expected_revision=original_revision + 1,
        ).status_code == 409,
    )

    with factory() as db:

        check(
            "Replay does not duplicate transfer reservation",
            db.query(
                TransferReservation
            ).filter_by(
                original_dispatch_id=rescue_id
            ).count() == 1,
        )


    from app.utils.security import create_access_token

    previous_lifecycle_checks = len(passed)

    # Resolve the actual assigned driver from
    # the isolated database.

    with factory() as db:

        candidate_user = db.get(
            User,
            candidate_driver_id,
        )

        candidate_email = candidate_user.email

    candidate_token = create_access_token({
        "sub": candidate_email,
        "role": "user",
    })

    actions_path = (
        f"/api/users/driver/transfers/"
        f"{active_transfer_id}/actions"
    )

    confirm_path = (
        f"/api/hospitals/transfers/"
        f"{active_transfer_id}/confirm"
    )

    cancel_path = (
        f"/api/hospitals/transfers/"
        f"{active_transfer_id}/cancel"
    )

    active_path = (
        "/api/users/driver/transfers/active"
    )

    hospital_path = (
        f"/api/hospitals/dispatches/"
        f"{rescue_id}/transfer"
    )

    def act(
        action,
        revision,
        auth=candidate_token,
    ):

        return req(
            "POST",
            actions_path,
            auth,
            {
                "action": action,
                "expected_revision": revision,
            },
        )

    def confirm(
        revision,
        request_id,
        auth=h1,
    ):

        return req(
            "POST",
            confirm_path,
            auth,
            {
                "expected_revision": revision,
                "request_id": request_id,
            },
        )

    def cancel(revision):

        return req(
            "POST",
            cancel_path,
            h1,
            {
                "expected_revision": revision,
                "reason": "Isolated test cancellation",
            },
        )

    def ensure_both_reserved():

        with factory() as db:

            assert db.get(
                Reservation,
                rescue_id,
            ) is not None

            assert db.get(
                TransferReservation,
                active_transfer_id,
            ) is not None

    refresh_test_gps()

    response = req(
        "GET",
        active_path,
        candidate_token,
    )

    check(
        "Replacement driver discovers active transfer",
        response.status_code == 200
        and data(response)["id"] == active_transfer_id,
    )

    response = req(
        "GET",
        hospital_path,
        h1,
    )

    check(
        "Hospital can retrieve active transfer",
        response.status_code == 200
        and data(response)["id"] == active_transfer_id,
    )

    response = req(
        "GET",
        active_path,
        other_login,
    )

    print(
        "Original driver lookup HTTP:",
        response.status_code,
    )

    print(
        "Original driver lookup response:",
        response.json(),
    )

    check(
        "Original driver cannot access replacement assignment",
        response.status_code == 200
        and data(response) in (None, {}),
    )

    check(
        "Unauthenticated transfer action blocked",
        act(
            "ACCEPT_TRANSFER",
            1,
            auth=None,
        ).status_code >= 400,
    )

    check(
        "Original driver cannot accept replacement transfer",
        act(
            "ACCEPT_TRANSFER",
            1,
            auth=other_login,
        ).status_code == 404,
    )

    check(
        "Victim cannot accept replacement transfer",
        act(
            "ACCEPT_TRANSFER",
            1,
            auth=victim,
        ).status_code == 404,
    )

    check(
        "Invalid transfer revision blocked",
        act(
            "ACCEPT_TRANSFER",
            999,
        ).status_code == 409,
    )

    check(
        "Transfer cannot skip acceptance",
        act(
            "START_TRANSFER",
            1,
        ).status_code == 409,
    )

    check(
        "Hospital cannot confirm before patient receipt",
        confirm(
            1,
            str(uuid4()),
        ).status_code == 409,
    )

    refresh_test_gps()

    accepted = act(
        "ACCEPT_TRANSFER",
        1,
    )

    print("\n=== TRANSFER ACCEPTANCE DIAGNOSTIC ===")

    print("HTTP status:", accepted.status_code)
    # Never print the protected transfer payload.

    with factory() as db:

        transfer = db.get(
            Transfer,
            active_transfer_id,
        )

        latest = db.get(
            Latest,
            candidate_id,
        )

        assignment = db.get(
            Assignment,
            candidate_id,
        )

        member = db.query(Membership).filter_by(
            hospital_id=hospital_id,
            user_id=candidate_driver_id,
        ).one()

        print("Transfer status:", transfer.status)
        print("Transfer revision:", transfer.revision)
        print("Transfer assigned:", transfer.assigned_at)
        print("GPS driver:", latest.driver_user_id)
        print("GPS dispatch:", latest.dispatch_id)
        print("GPS captured:", latest.captured_at)
        print("GPS received:", latest.received_at)
        print("GPS accuracy:", latest.accuracy_m)
        print("GPS mock:", latest.is_mock)
        print("GPS assignment:", latest.assignment_started_at)
        print("Assignment created:", assignment.assigned_at)
        print("Membership updated:", member.updated_at)
        print("Duty status:", member.duty_status)
        print("Current UTC:", datetime.now(timezone.utc))

    print("=== END DIAGNOSTIC ===\n")
    check("Active hold excludes replacement from ready list", candidate_id not in ready_ids())

    check(
        "Replacement driver accepts transfer",
        accepted.status_code == 200
        and data(accepted)["status"] == "ACCEPTED",
    )

    check("Assignment replay after acceptance", data(assign_transfer(
        expected_revision=original_revision, request_id=winning_request_id))["id"] == active_transfer_id)
    check("Changed assignment revision not replayable", assign_transfer(
        expected_revision=original_revision + 1, request_id=winning_request_id).status_code == 409)
    with patch.dict(os.environ, AMBULANCE_TRANSFER_SCHEMA_READY="false"):
        with factory() as db:
            check("Hold remains enforced with rollout disabled",
                  transfer_resource_is_busy(db, driver_user_id=candidate_driver_id))
    check("Transfer appears in driver assignment monitor",
          data(req("GET", "/api/users/driver/dispatches/active", candidate_token))["transfer"]["id"] == active_transfer_id)
    replay = act(
        "ACCEPT_TRANSFER",
        1,
    )

    check(
        "Duplicate transfer acceptance safely replayed",
        replay.status_code == 200
        and data(replay)["revision"] == 2,
    )

    ensure_both_reserved()

    refresh_test_gps()

    started = act(
        "START_TRANSFER",
        2,
    )

    check(
        "Replacement driver starts transfer journey",
        started.status_code == 200
        and data(started)["status"] == "EN_ROUTE",
    )

    with factory() as db:

        old_gps = db.get(
            Latest,
            original_ambulance_id,
        )

        replacement_gps = db.get(
            Latest,
            candidate_id,
        )

        replacement_gps.latitude = (
            old_gps.latitude + 0.05
        )

        replacement_gps.longitude = (
            old_gps.longitude
        )

        db.commit()

    refresh_test_gps()

    from app.routers import routing
    from app.models import AmbulanceRouteState as State

    class IsolatedRoads:
        provider, profile, retention = "ors", "driving-car", 300
        calls = 0
        async def plan(self, origin, destination, refresh=False):
            self.calls += 1
            return dict(geometry=dict(type="LineString", coordinates=[
                [origin.longitude, origin.latitude],
                [destination.longitude, destination.latitude]
            ]), calculated_at=datetime.now(timezone.utc).isoformat(),
                        distance_m=origin.separation(destination) * 1.05, duration_s=600)

    fake = IsolatedRoads()
    def nav_transfer():
        return data(req("GET", active_path + "?navigation=true", candidate_token))
    with patch.dict(os.environ, AMBULANCE_ENABLE_AUTO_ROUTING="true"), patch.object(routing, "roads", fake):
        check("Unauthorized navigation blocked", data(req("GET", active_path+"?navigation=true", victim)) in (None, {}))
        initial = nav_transfer()
        check("Transfer route geometry, ETA and location", initial["route_available"]
              and initial["eta_seconds"] > 0 and initial["location"]["is_live"]
              and initial["route"]["geometry"]["type"] == "LineString")
        check("Route reused on repeated poll", nav_transfer()["route"]["id"] == initial["route"]["id"] and fake.calls == 1)
        for step in range(1, 4):
            with factory() as db:
                fix = db.get(Latest, candidate_id)
                fix.longitude += 0.003
                fix.captured_at += timedelta(seconds=1)
                fix.sequence_number += 1
                db.commit()
            deviating = nav_transfer()
            check("Off-route sample suppresses ETA " + str(step),
                  deviating["eta_seconds"] is None and not deviating["route_available"])
        check("Deviation cooldown enforced", fake.calls == 1 and deviating["route_status"] == "REROUTE_COOLDOWN")
        with factory() as db:
            db.get(State, (rescue_id, "TO_TRANSFER")).last_attempt_at -= timedelta(seconds=32)
            fix = db.get(Latest, candidate_id)
            fix.captured_at += timedelta(seconds=1)
            fix.sequence_number += 1
            db.commit()
        rerouted = nav_transfer()
        check("Confirmed deviation replaces route", fake.calls == 2 and rerouted["route"]["version"] == 2)
        with factory() as db:
            db.get(Latest, candidate_id).received_at -= timedelta(seconds=60)
            db.commit()
        stale = nav_transfer()
        check("Stale transfer GPS hides route", not stale["route_available"] and stale["eta_seconds"] is None)
    refresh_test_gps()
    check(
        "Distant replacement ambulance cannot mark arrival",
        act(
            "ARRIVE_AT_TRANSFER",
            3,
        ).status_code == 409,
    )

    with factory() as db:

        old_gps = db.get(
            Latest,
            original_ambulance_id,
        )

        replacement_gps = db.get(
            Latest,
            candidate_id,
        )

        replacement_gps.latitude = (
            old_gps.latitude
        )

        replacement_gps.longitude = (
            old_gps.longitude
        )

        db.commit()

    refresh_test_gps()

    # Pre-existing arrival contract
    arrived = act(
        "ARRIVE_AT_TRANSFER",
        3,
    )

    check(
        "GPS-verified transfer arrival accepted",
        arrived.status_code == 200
        and data(arrived)["status"] == "ARRIVED",
    )

    ensure_both_reserved()

    refresh_test_gps()

    received = act(
        "CONFIRM_PATIENT_RECEIVED",
        4,
    )

    check(
        "Replacement driver confirms patient receipt",
        received.status_code == 200
        and data(received)["status"] == "PATIENT_RECEIVED",
    )

    ensure_both_reserved()

    check(
        "Patient receipt does not prematurely release rescue",
        True,
    )

    check(
        "Transfer cancellation blocked after patient receipt",
        cancel(5).status_code == 409,
    )

    check(
        "Stale hospital confirmation revision blocked",
        confirm(
            4,
            str(uuid4()),
        ).status_code == 409,
    )

    check(
        "Driver cannot confirm hospital transfer",
        confirm(
            5,
            str(uuid4()),
            auth=candidate_token,
        ).status_code >= 400,
    )

    refresh_test_gps()

    # Inject reservation insertion failure during
    # final confirmation and verify both holds
    # are restored.

    from sqlalchemy.orm import Session
    from sqlalchemy.exc import IntegrityError
    from unittest.mock import patch

    real_add = Session.add

    failures = []

    def inject_confirmation_failure(
        session,
        instance,
        *args,
        **kwargs,
    ):

        if (
            isinstance(instance, Reservation)
            and instance.ambulance_id == candidate_id
        ):

            failures.append(True)

            raise IntegrityError(
                "Injected transfer confirmation failure",
                {},
                RuntimeError("Isolated test"),
            )

        return real_add(
            session,
            instance,
            *args,
            **kwargs,
        )

    with patch.object(
        Session,
        "add",
        inject_confirmation_failure,
    ):

        failed = confirm(
            5,
            str(uuid4()),
        )

    check(
        "Transfer confirmation failure injected",
        len(failures) == 1
        and failed.status_code == 409,
    )

    ensure_both_reserved()

    with factory() as db:

        transfer = db.get(
            Transfer,
            active_transfer_id,
        )

        check(
            "Failed confirmation preserves patient receipt",
            transfer.status == "PATIENT_RECEIVED"
            and transfer.revision == 5,
        )

        check(
            "Failed confirmation creates no orphan rescue",
            db.query(Dispatch).filter_by(
                replaced_dispatch_id=rescue_id
            ).count() == 0,
        )

    refresh_test_gps()

    confirmation_id = str(uuid4())

    completed = confirm(
        5,
        confirmation_id,
    )

    check(
        "Hospital confirms completed physical transfer",
        completed.status_code == 200
        and data(completed)["status"] == "COMPLETED",
    )

    replacement_id = data(
        completed
    )["replacement_dispatch_id"]

    with factory() as db:

        old = db.get(
            Dispatch,
            rescue_id,
        )

        new = db.get(
            Dispatch,
            replacement_id,
        )

        transfer = db.get(
            Transfer,
            active_transfer_id,
        )

        check(
            "Original rescue marked replaced",
            old.status == "REPLACED",
        )

        check(
            "Replacement continues from patient picked up",
            new.status == "PATIENT_PICKED_UP",
        )

        check(
            "Replacement preserves original accident",
            new.accident_id == old.accident_id,
        )

        check(
            "Replacement preserves rescue history link",
            new.replaced_dispatch_id == old.id,
        )

        check(
            "Original reservation released",
            db.get(
                Reservation,
                rescue_id,
            ) is None,
        )

        check(
            "Temporary transfer reservation released",
            db.get(
                TransferReservation,
                active_transfer_id,
            ) is None,
        )

        new_hold = db.get(
            Reservation,
            replacement_id,
        )

        check(
            "Replacement rescue owns active reservation",
            new_hold is not None
            and new_hold.ambulance_id == candidate_id
            and new_hold.driver_user_id == candidate_driver_id,
        )

        check(
            "Exactly one accident reservation after transfer",
            db.query(
                Reservation
            ).filter_by(
                accident_id=incident_id
            ).count() == 1,
        )

        check(
            "Original ambulance taken out of service",
            db.get(
                Ambulance,
                original_ambulance_id,
            ).fleet_status == "OUT_OF_SERVICE",
        )

        check(
            "Original driver marked off duty",
            db.query(
                Membership
            ).filter_by(
                hospital_id=hospital_id,
                user_id=original_driver_id,
            ).one().duty_status == "OFF_DUTY",
        )

        check(
            "Replacement driver remains on duty",
            db.query(
                Membership
            ).filter_by(
                hospital_id=hospital_id,
                user_id=candidate_driver_id,
            ).one().duty_status == "ON_DUTY",
        )

        check(
            "Patient transfer completion timestamps persisted",
            transfer.patient_received_at is not None
            and transfer.confirmed_by_hospital_at is not None
            and transfer.completed_at is not None,
        )

        check(
            "Accident remains in active rescue",
            db.get(
                Accident,
                incident_id,
            ).status == "ambulance_dispatched",
        )

        check(
            "Hospital alert points to replacement ambulance",
            db.get(
                HospitalEmergencyAlert,
                alert_id,
            ).ambulance_number
            == db.get(
                Ambulance,
                candidate_id,
            ).registration_number,
        )

    check("Original assignment replay after completion", data(assign_transfer(
        expected_revision=original_revision, request_id=winning_request_id))["replacement_dispatch_id"] == replacement_id)
    old_path = f"/api/users/rescues/{rescue_id}/tracking"
    renewed = data(req("GET", old_path, victim))
    check("Old rescue resolves to replacement", renewed["dispatch_id"] == replacement_id
          and renewed["requested_dispatch_id"] == rescue_id and renewed["ambulance"]["id"] == candidate_id)
    check("Old GPS and navigation never carried forward", renewed["location"] is None
          and renewed["route"] is None and renewed["eta_seconds"] is None)
    check("Revoked contact denied replacement", req("GET", old_path, unrelated_user).status_code == 404)
    check("Old driver cannot navigate replacement", req("GET",
        f"/api/users/driver/dispatches/{rescue_id}/navigation", other_login).status_code == 404)
    with factory() as db:
        db.get(EmergencyContact, contact_id).status = "ACCEPTED"
        db.commit()
    check("Paired family can track through old ID", data(req("GET", old_path, unrelated_user))["dispatch_id"] == replacement_id)
    from app.routers import ambulance_stream
    from fastapi.security import HTTPAuthorizationCredentials
    with patch.object(ambulance_stream, "SessionLocal", factory):
        def socket_snapshot():
            return ambulance_stream.authorized_snapshot(
                HTTPAuthorizationCredentials(scheme="Bearer", credentials=unrelated_user), rescue_id, "user")
        check("Socket resolves authorized chain", socket_snapshot()[1]["dispatch_id"] == replacement_id)
        with factory() as db:
            db.get(EmergencyContact, contact_id).status = "REVOKED"
            db.commit()
        check("Socket rechecks consent on every update", socket_snapshot()[0] == "NOT_AVAILABLE")
    replay = confirm(
        5,
        confirmation_id,
    )

    check(
        "Hospital confirmation safely replayed",
        replay.status_code == 200
        and data(replay)["replacement_dispatch_id"]
            == replacement_id,
    )

    check(
        "Conflicting confirmation UUID blocked",
        confirm(
            5,
            str(uuid4()),
        ).status_code == 409,
    )

    response = req(
        "GET",
        active_path,
        candidate_token,
    )

    check(
        "Completed transfer removed from active assignments",
        response.status_code == 200
        and data(response) in (None, {}),
    )

    for flag in (
        "AMBULANCE_ENABLE_PATIENT_TRANSFER",
        "AMBULANCE_ENABLE_REGISTERED_DISPATCH",
        "AMBULANCE_ENABLE_REPLACEMENT",
        "AMBULANCE_TRANSFER_SCHEMA_READY",
    ):

        os.environ[flag] = "false"

    print("\n=== FINAL RESULT ===")
    print("Previous checks:", previous_lifecycle_checks)
    print(
        "New lifecycle checks:",
        len(passed) - previous_lifecycle_checks,
    )
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("Patient transfer lifecycle: PASS")
    print("Confirmation rollback: PASS")
    print("Atomic reservation swap: PASS")
    print("Replacement rescue: PATIENT_PICKED_UP")
    print("Database engine: Private MySQL")
    print("Live TiDB modified: NO")
