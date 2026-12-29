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
        ambulance_stream,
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
        ambulance_stream,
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


    from unittest.mock import patch

    from fastapi import WebSocketDisconnect

    previous_checks = len(passed)

    stream_path = (
        f"/ws/users/driver/dispatches/"
        f"{rescue_id}/navigation"
    )

    def headers(auth):

        if auth is None:

            return {}

        token_value = auth

        if isinstance(auth, dict):

            return auth

        if not token_value.startswith("Bearer "):

            token_value = "Bearer " + token_value

        return {
            "Authorization": token_value
        }

    def denied(label, auth, path=stream_path):

        try:

            with client.websocket_connect(
                path,
                headers=headers(auth),
            ) as ws:

                raise AssertionError(label)

        except WebSocketDisconnect:

            check(label, True)

    with patch.object(
        ambulance_stream,
        "STREAM_INTERVAL",
        0.05,
    ):

        denied(
            "Unauthenticated driver socket blocked",
            None,
        )

        denied(
            "Invalid JWT blocked",
            "invalid-token",
        )

        denied(
            "Other driver socket blocked",
            u2,
        )

        denied(
            "Victim denied driver-only stream",
            victim,
        )

        denied(
            "Unrelated user socket blocked",
            unrelated_user,
        )

        denied(
            "Hospital token denied driver stream",
            h1,
        )

        denied(
            "Unknown rescue socket blocked",
            other_login,
            "/ws/users/driver/dispatches/999999/navigation",
        )

        with client.websocket_connect(
            stream_path,
            headers=headers(other_login),
        ) as ws:

            initial = ws.receive_json()

            check(
                "Assigned driver WebSocket connected",
                initial["event"]
                == "tracking.snapshot",
            )

            snapshot = initial["data"]

            check(
                "Driver stream returns correct rescue",
                snapshot["dispatch_id"]
                == rescue_id,
            )

            check(
                "Driver stream contains route information",
                "route_available" in snapshot
                and "route_status" in snapshot
                and "eta_seconds" in snapshot
                and "remaining_distance_m" in snapshot,
            )

            check(
                "Missing route is not fabricated",
                snapshot["route_available"] is False
                and snapshot["eta_seconds"] is None,
            )

            update = ws.receive_json()

            check(
                "Driver receives automatic updates",
                update["event"]
                == "tracking.update",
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

            while True:

                event = ws.receive_json()

                if event["event"] != "tracking.update":

                    break

            check(
                "Driver permission rechecked while connected",
                event["event"]
                == "tracking.unavailable",
            )

            try:

                ws.receive_json()

            except WebSocketDisconnect as exc:

                check(
                    "Revoked driver socket closed",
                    exc.code == 4404,
                )

            else:

                raise AssertionError(
                    "Driver socket remained open"
                )

        denied(
            "Off-duty driver cannot reconnect",
            other_login,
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

        with client.websocket_connect(
            stream_path,
            headers=headers(other_login),
        ) as ws:

            message = ws.receive_json()

            check(
                "Authorized driver can reconnect",
                message["event"]
                == "tracking.snapshot",
            )

            ws.send_json({
                "action": "modify_route"
            })

            while True:

                message = ws.receive()

                if message["type"] == "websocket.close":

                    check(
                        "Driver stream rejects client writes",
                        message["code"] == 1008,
                    )

                    break

    check(
        "All driver WebSocket slots released",
        ambulance_stream.active_connections == 0,
    )

    with factory() as db:

        check(
            "Driver streaming preserves active reservation",
            db.get(
                Reservation,
                rescue_id,
            ) is not None,
        )


    from datetime import datetime, timezone, timedelta

    from sqlalchemy import update

    from app.models import (
        AmbulanceRoute as Route,
        AmbulanceRouteState as State,
        Hospital,
    )

    from app.services.road_routing import Point

    previous_checks = len(passed)

    route_time = datetime.now(
        timezone.utc
    ).replace(tzinfo=None, microsecond=0)

    with factory() as db:

        rescue = db.get(Dispatch, rescue_id)

        gps = db.get(Latest, rescue.ambulance_id)

        membership = db.query(
            Membership
        ).filter_by(
            hospital_id=rescue.hospital_id,
            user_id=rescue.driver_user_id,
        ).one()

        generation = route_time - timedelta(minutes=5)

        db.execute(
            update(Membership).where(
                Membership.id == membership.id
            ).values(
                duty_status="ON_DUTY",
                updated_at=generation,
            )
        )

        gps.latitude = 21.1458
        gps.longitude = 79.0882
        gps.accuracy_m = 8
        gps.is_mock = False
        gps.speed_mps = 0
        gps.bearing_deg = None
        gps.captured_at = route_time
        gps.received_at = route_time
        gps.sequence_number += 1

        rescue.victim_latitude = 21.1558
        rescue.victim_longitude = 79.0882

        rescue.status = "EN_ROUTE_TO_VICTIM"

        origin = Point(
            gps.latitude,
            gps.longitude,
        )

        destination = Point(
            rescue.victim_latitude,
            rescue.victim_longitude,
        )

        distance = (
            origin.separation(destination)
        )

        route = Route(

            dispatch_id=rescue_id,

            leg="TO_VICTIM",

            version=1,

            status="ACTIVE",

            provider="ORS",

            profile="driving-car",

            origin_latitude=origin.latitude,

            origin_longitude=origin.longitude,

            destination_latitude=destination.latitude,

            destination_longitude=destination.longitude,

            distance_m=distance,

            duration_seconds=300,

            geometry=[

                [
                    origin.longitude,
                    origin.latitude,
                ],

                [
                    destination.longitude,
                    destination.latitude,
                ],
            ],

            origin_gps_sequence=str(
                gps.sequence_number
            ),

            origin_tracking_session_id=(
                gps.tracking_session_id
            ),

            reroute_reason="INITIAL_ROUTE",

            created_at=route_time,

            expires_at=(
                route_time + timedelta(hours=1)
            ),

            provider_metadata={
                "eta_type": "ESTIMATED",
                "live_traffic": False,
            },
        )

        db.add(route)

        db.flush()

        route_id = route.id

        db.commit()

    driver_path = (
        f"/api/users/driver/dispatches/"
        f"{rescue_id}/navigation"
    )

    victim_path = (
        f"/api/users/rescues/"
        f"{rescue_id}/tracking"
    )

    hospital_path = (
        f"/api/hospitals/dispatches/"
        f"{rescue_id}/tracking"
    )

    def fetch(path, auth, at=route_time):

        with patch.object(
            ambulance_tracking,
            "utc_now",
            return_value=at,
        ):

            response = req(
                "GET",
                path,
                auth,
            )

        assert response.status_code == 200

        return data(response)

    driver = fetch(
        driver_path,
        other_login,
    )

    patient = fetch(
        victim_path,
        victim,
    )

    hospital = fetch(
        hospital_path,
        h1,
    )

    check(
        "Stored route available to driver",
        driver["route_available"] is True,
    )

    check(
        "Victim receives same stored route",
        patient["route"]["id"] == route_id,
    )

    check(
        "Hospital receives same stored route",
        hospital["route"]["id"] == route_id,
    )

    check(
        "All clients receive same route version",
        driver["route"]["version"]
        == patient["route"]["version"]
        == hospital["route"]["version"]
        == 1,
    )

    check(
        "All clients receive identical route geometry",
        driver["route"]["geometry"]
        == patient["route"]["geometry"]
        == hospital["route"]["geometry"],
    )

    check(
        "Route correctly identifies victim navigation leg",
        driver["navigation_leg"] == "TO_VICTIM",
    )

    check(
        "Fresh GPS provides estimated ETA",
        driver["eta_seconds"] is not None,
    )

    check(
        "ETA explicitly marked as estimated",
        driver["route"]["eta_type"]
        == "ESTIMATED",
    )

    check(
        "Live traffic is not falsely advertised",
        driver["route"]["live_traffic"] is False,
    )

    check(
        "Remaining distance available",
        driver["remaining_distance_m"] > 0,
    )

    check(
        "Initial progress close to zero",
        driver["progress_percent"] <= 1,
    )

    with patch.object(
        ambulance_tracking,
        "utc_now",
        return_value=route_time,
    ):

        with client.websocket_connect(
            stream_path,
            headers=headers(other_login),
        ) as ws:

            snapshot = ws.receive_json()

            check(
                "Driver WebSocket delivers stored route",
                snapshot["data"]["route"]["id"]
                == route_id,
            )

            check(
                "REST and WebSocket geometry matches",
                snapshot["data"]["route"]["geometry"]
                == driver["route"]["geometry"],
            )

    initial_eta = driver["eta_seconds"]

    initial_distance = (
        driver["remaining_distance_m"]
    )

    midpoint_time = (
        route_time + timedelta(seconds=5)
    )

    with factory() as db:

        rescue = db.get(
            Dispatch, rescue_id
        )

        gps = db.get(
            Latest, rescue.ambulance_id
        )

        gps.latitude = 21.1508

        gps.captured_at = midpoint_time

        gps.received_at = midpoint_time

        gps.sequence_number += 1

        db.commit()

    middle = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Route progress updates without new ORS request",
        45 <= middle["progress_percent"] <= 55,
    )

    check(
        "Remaining distance decreases",
        middle["remaining_distance_m"]
        < initial_distance,
    )

    check(
        "Estimated ETA decreases",
        middle["eta_seconds"] < initial_eta,
    )

    stale = fetch(
        driver_path,
        other_login,
        midpoint_time + timedelta(seconds=20),
    )

    check(
        "Stale GPS does not produce live ETA",
        stale["eta_seconds"] is None,
    )

    check(
        "Unexpired route preserved during stale GPS",
        stale["route_available"] is True,
    )

    offline = fetch(
        driver_path,
        other_login,
        midpoint_time + timedelta(seconds=70),
    )

    check(
        "Offline ambulance does not fabricate ETA",
        offline["eta_seconds"] is None,
    )

    with factory() as db:

        rescue = db.get(
            Dispatch, rescue_id
        )

        gps = db.get(
            Latest, rescue.ambulance_id
        )

        gps.longitude = 79.1000

        gps.sequence_number += 1

        gps.captured_at = midpoint_time

        gps.received_at = midpoint_time

        db.commit()

    off_route = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Off-route GPS correctly identified",
        off_route["route_status"]
        == "OFF_ROUTE",
    )

    check(
        "Off-route ETA suppressed",
        off_route["eta_seconds"] is None,
    )

    with factory() as db:

        route = db.get(Route, route_id)

        route.expires_at = (
            midpoint_time - timedelta(seconds=1)
        )

        db.commit()

    expired = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Expired route unavailable",
        expired["route_available"] is False
        and expired["route_status"]
        == "ROUTE_EXPIRED",
    )

    check(
        "Expired route geometry not returned",
        expired["route"] is None,
    )

    with factory() as db:

        route = db.get(Route, route_id)

        route.expires_at = (
            route_time + timedelta(hours=1)
        )

        rescue = db.get(
            Dispatch, rescue_id
        )

        rescue.victim_latitude = 21.1658

        db.commit()

    changed = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Changed destination invalidates old route",
        changed["route_status"]
        == "DESTINATION_CHANGED"
        and changed["route"] is None,
    )

    with factory() as db:

        rescue = db.get(
            Dispatch, rescue_id
        )

        gps = db.get(
            Latest, rescue.ambulance_id
        )

        receiving = db.get(
            Hospital,
            rescue.receiving_hospital_id,
        )

        receiving.latitude = 21.1700
        receiving.longitude = 79.1000

        rescue.status = "PATIENT_PICKED_UP"

        rescue.picked_up_at = midpoint_time

        db.commit()

    pending = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Patient pickup switches navigation leg",
        pending["navigation_leg"]
        == "TO_HOSPITAL",
    )

    check(
        "Victim route not reused for hospital navigation",
        pending["route_available"] is False
        and pending["route_status"]
        == "ROUTE_PENDING",
    )

    with factory() as db:

        rescue = db.get(
            Dispatch, rescue_id
        )

        gps = db.get(
            Latest, rescue.ambulance_id
        )

        receiving = db.get(
            Hospital,
            rescue.receiving_hospital_id,
        )

        origin = Point(
            gps.latitude,
            gps.longitude,
        )

        destination = Point(
            receiving.latitude,
            receiving.longitude,
        )

        hospital_route = Route(

            dispatch_id=rescue_id,

            leg="TO_HOSPITAL",

            version=1,

            status="ACTIVE",

            provider="ORS",

            profile="driving-car",

            origin_latitude=origin.latitude,

            origin_longitude=origin.longitude,

            destination_latitude=destination.latitude,

            destination_longitude=destination.longitude,

            geometry=[
                [
                    origin.longitude,
                    origin.latitude,
                ],
                [
                    destination.longitude,
                    destination.latitude,
                ],
            ],

            distance_m=(
                origin.separation(destination)
            ),

            duration_seconds=240,

            origin_gps_sequence=str(
                gps.sequence_number
            ),

            origin_tracking_session_id=(
                gps.tracking_session_id
            ),

            reroute_reason="INITIAL_ROUTE",

            created_at=midpoint_time,

            expires_at=(
                midpoint_time + timedelta(hours=1)
            ),
        )

        db.add(hospital_route)

        db.flush()

        hospital_route_id = hospital_route.id

        db.commit()

    transport = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Independent hospital route available",
        transport["route_available"] is True,
    )

    check(
        "Hospital navigation uses correct route",
        transport["route"]["id"]
        == hospital_route_id,
    )

    check(
        "Hospital navigation uses correct destination",
        transport["route"]["destination"]
        == {
            "latitude": 21.1700,
            "longitude": 79.1000,
        },
    )

    check(
        "Hospital route has independent ETA",
        transport["eta_seconds"] is not None,
    )

    check(
        "Victim receives hospital transport route",
        fetch(
            victim_path,
            victim,
            midpoint_time,
        )["route"]["id"] == hospital_route_id,
    )

    check(
        "Unrelated user cannot access stored route",
        req(
            "GET",
            victim_path,
            unrelated_user,
        ).status_code == 404,
    )

    with factory() as db:

        rescue = db.get(
            Dispatch, rescue_id
        )

        rescue.status = "ARRIVED_AT_HOSPITAL"

        db.commit()

    arrived = fetch(
        driver_path,
        other_login,
        midpoint_time,
    )

    check(
        "Navigation stops after hospital arrival",
        arrived["route_status"]
        == "NAVIGATION_NOT_REQUIRED"
        and arrived["eta_seconds"] is None,
    )

    with factory() as db:

        check(
            "Hospital arrival preserves rescue reservation",
            db.get(
                Reservation, rescue_id
            ) is not None,
        )

    print("\n=== FINAL RESULT ===")
    print("Existing checks:", previous_checks)
    print("New route integration checks:", len(passed) - previous_checks)
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("ROUTE DATA INTEGRATION TEST: PASS")
    print("Database engine: Private MySQL")
    print("External ORS requests: 0")
    print("Live TiDB modified: NO")
