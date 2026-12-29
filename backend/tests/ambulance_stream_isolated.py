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
    from app.utils.security import create_access_token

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

        member = db.get(Membership, 1)

        original_duty_generation = member.updated_at

        member.duty_status = "OFF_DUTY"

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

        from sqlalchemy import update

        db.execute(
            update(Membership)
            .where(Membership.id == 1)
            .values(
                duty_status="ON_DUTY",
                updated_at=original_duty_generation,
            )
        )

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


    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from app.routers import ambulance_stream

    previous_checks = len(passed)

    stream_app = FastAPI()

    stream_app.include_router(
        ambulance_stream.router
    )

    ws_user_path = (
        f"/ws/users/rescues/{dispatch_id}/tracking"
    )

    ws_hospital_path = (
        f"/ws/hospitals/dispatches/{dispatch_id}/tracking"
    )

    def headers(auth):

        if auth is None:
            return {}

        if isinstance(auth, dict):
            return auth

        if auth.lower().startswith("bearer "):
            return {"Authorization": auth}

        return {"Authorization": f"Bearer {auth}"}

    def denied(ws_client, label, path, auth, code):

        try:

            with ws_client.websocket_connect(
                path,
                headers=headers(auth),
            ):

                raise AssertionError(
                    "Unauthorized connection accepted"
                )

        except WebSocketDisconnect as exc:

            check(label, exc.code == code)

    def receive_event(socket, expected):

        for attempt in range(20):

            event = socket.receive_json()

            if event["event"] == expected:
                return event

        raise AssertionError(
            f"Expected event not received: {expected}"
        )

    def expect_close(socket, code):

        try:

            socket.receive_json()

        except WebSocketDisconnect as exc:

            assert exc.code == code, exc.code

            return

        raise AssertionError(
            "Expected socket disconnection"
        )

    with patch.object(
        ambulance_stream,
        "STREAM_INTERVAL",
        0.2,
    ):

        with patch.object(
            ambulance_tracking,
            "utc_now",
            return_value=base_time + timedelta(
                seconds=111
            ),
        ):

            with TestClient(stream_app) as ws_client:

                denied(
                    ws_client,
                    "Unauthenticated WebSocket blocked",
                    ws_user_path,
                    None,
                    4401,
                )

                denied(
                    ws_client,
                    "Invalid JWT WebSocket blocked",
                    ws_user_path,
                    "invalid-test-token",
                    4401,
                )

                denied(
                    ws_client,
                    "Wrong account role blocked",
                    ws_user_path,
                    h1,
                    4401,
                )

                denied(
                    ws_client,
                    "Unrelated user WebSocket blocked",
                    ws_user_path,
                    unrelated_user,
                    4404,
                )

                denied(
                    ws_client,
                    "Unrelated hospital WebSocket blocked",
                    ws_hospital_path,
                    h2,
                    4404,
                )

                with ws_client.websocket_connect(
                    ws_hospital_path,
                    headers=headers(h1),
                ) as socket:

                    event = socket.receive_json()

                    check(
                        "Hospital receives initial snapshot",
                        event["event"] == "tracking.snapshot",
                    )

                    check(
                        "Hospital receives correct dispatch",
                        event["data"]["dispatch_id"]
                        == dispatch_id,
                    )

                    event = receive_event(
                        socket,
                        "tracking.update",
                    )

                    check(
                        "Hospital receives automatic updates",
                        event["data"]["dispatch_id"]
                        == dispatch_id,
                    )

                with ws_client.websocket_connect(
                    ws_user_path,
                    headers=headers(victim),
                ) as socket:

                    initial = socket.receive_json()

                    check(
                        "Victim receives initial snapshot",
                        initial["event"]
                        == "tracking.snapshot",
                    )

                    response = upload(
                        auth=other_login,
                        sequence=3,
                        offset=110,
                        latitude=21.147123456,
                        longitude=79.090123456,
                    )

                    expect(
                        "Driver GPS updated during streaming",
                        response,
                        200,
                    )

                    for attempt in range(20):

                        event = receive_event(
                            socket,
                            "tracking.update",
                        )

                        location = event["data"]["location"]

                        if (
                            location
                            and abs(
                                location["latitude"]
                                - 21.147123456
                            ) < 1e-9
                        ):
                            break

                    else:

                        raise AssertionError(
                            "Updated GPS not streamed"
                        )

                    check(
                        "New persisted GPS delivered to victim",
                        True,
                    )

                    check(
                        "Private session identity not streamed",
                        "tracking_session_id"
                        not in location,
                    )

                    check(
                        "No fabricated ETA in stream",
                        event["data"]["eta_seconds"] is None,
                    )

                # Enable paired contact access in test data.

                with factory() as db:

                    contact = db.get(
                        EmergencyContact, contact_id
                    )

                    contact.status = "ACCEPTED"
                    contact.paired_at = utc_now()

                    db.commit()

                with ws_client.websocket_connect(
                    ws_user_path,
                    headers=headers(unrelated_user),
                ) as socket:

                    event = socket.receive_json()

                    check(
                        "Paired contact WebSocket accepted",
                        event["event"]
                        == "tracking.snapshot",
                    )

                    with factory() as db:

                        db.get(
                            EmergencyContact, contact_id
                        ).status = "REVOKED"

                        db.commit()

                    event = receive_event(
                        socket,
                        "tracking.unavailable",
                    )

                    check(
                        "Connected revoked contact loses access",
                        "data" not in event,
                    )

                    expect_close(socket, 4404)

                    check(
                        "Revoked contact socket closed",
                        True,
                    )

                with ws_client.websocket_connect(
                    ws_user_path,
                    headers=headers(victim),
                ) as socket:

                    socket.receive_json()

                    with factory() as db:

                        db.get(User, 4).is_active = False

                        db.commit()

                    event = receive_event(
                        socket,
                        "tracking.authentication_expired",
                    )

                    check(
                        "Inactive account detected during stream",
                        "data" not in event,
                    )

                    expect_close(socket, 4401)

                    check(
                        "Inactive account socket closed",
                        True,
                    )

                with factory() as db:

                    db.get(User, 4).is_active = True

                    db.commit()

                with ws_client.websocket_connect(
                    ws_user_path,
                    headers=headers(victim),
                ) as socket:

                    socket.receive_json()

                    socket.send_json({
                        "action": "unauthorized_write"
                    })

                    # A previously queued update may arrive
                    # before the protocol close message.

                    for attempt in range(20):

                        try:

                            socket.receive_json()

                        except WebSocketDisconnect as exc:

                            assert exc.code == 1008

                            break

                    else:

                        raise AssertionError(
                            "Unexpected client message accepted"
                        )

                    check(
                        "Client write messages rejected",
                        True,
                    )

                with patch.object(
                    ambulance_stream,
                    "MAX_CONNECTIONS_PER_WORKER",
                    0,
                ):

                    denied(
                        ws_client,
                        "Connection capacity limit enforced",
                        ws_user_path,
                        victim,
                        1013,
                    )

                # Simulate rescue completion only in
                # the private test database.

                with ws_client.websocket_connect(
                    ws_user_path,
                    headers=headers(victim),
                ) as socket:

                    socket.receive_json()

                    with factory() as db:

                        db.delete(
                            db.get(
                                Reservation, dispatch_id
                            )
                        )

                        db.get(
                            Dispatch, dispatch_id
                        ).status = "COMPLETED"

                        db.commit()

                    event = receive_event(
                        socket,
                        "tracking.unavailable",
                    )

                    check(
                        "Rescue completion detected by stream",
                        "data" not in event,
                    )

                    expect_close(socket, 4404)

                    check(
                        "Completed rescue socket closed",
                        True,
                    )

                denied(
                    ws_client,
                    "Completed rescue reconnection blocked",
                    ws_user_path,
                    victim,
                    4404,
                )

    check(
        "All WebSocket connection slots released",
        ambulance_stream.active_connections == 0,
    )

    print("\n=== FINAL RESULT ===")
    print("Existing checks:", previous_checks)
    print("New WebSocket checks:", len(passed) - previous_checks)
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("WEBSOCKET TRACKING TEST: PASS")
    print("Database engine: Private MySQL")
    print("Live TiDB modified: NO")
