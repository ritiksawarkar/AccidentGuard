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

        tables = [
            table
            for table in metadata.sorted_tables
            if table.name not in (
                "ambulance_routes",
                "ambulance_route_states",
            )
        ]

        metadata.create_all(engine, tables=tables)

        migration = (
            Path(__file__).resolve().parents[1]
            / "migrations/ambulance_routing_v4.sql"
        )

        sql = migration.read_text(encoding="utf-8-sig")

        sql = "\n".join(
            line for line in sql.splitlines()
            if not line.strip().startswith("--")
        )

        with engine.begin() as conn:

            for statement in sql.split(";"):

                if statement.strip():

                    conn.exec_driver_sql(
                        statement.strip()
                    )

        print("PASS: Route V4 migration applied to private MySQL")

        migration_v5 = (
            Path(__file__).resolve().parents[1]
            / "migrations/ambulance_route_coordination_v5.sql"
        )

        sql_v5 = migration_v5.read_text(
            encoding="utf-8-sig"
        )

        sql_v5 = "\n".join(
            line for line in sql_v5.splitlines()
            if not line.strip().startswith("--")
        )

        with engine.begin() as conn:

            for statement in sql_v5.split(";"):

                if statement.strip():

                    conn.exec_driver_sql(
                        statement.strip()
                    )

        print("PASS: Route coordination V5 migration applied")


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


    from app.models import AmbulanceRoute as Route
    from sqlalchemy import inspect
    from sqlalchemy.exc import IntegrityError

    previous_checks = len(passed)

    with factory() as db:

        inspector = inspect(db.get_bind())

        check(
            "Route table exists",
            "ambulance_routes"
            in inspector.get_table_names(),
        )

        check(
            "Route foreign keys verified",
            len(
                inspector.get_foreign_keys(
                    "ambulance_routes"
                )
            ) == 2,
        )

    # Synthetic route geometry for database testing only.
    # No ORS request is made.

    geometry = [
        [79.088212345, 21.145812345],
        [79.089000000, 21.146000000],
        [79.090123456, 21.147123456],
    ]

    steps = [
        {
            "instruction": "Isolated test instruction",
            "distance": 150.5,
            "duration": 35.0,
            "way_points": [0, 2],
        }
    ]

    def make_route(
        leg="TO_VICTIM",
        version=1,
        **changes,
    ):

        values = {
            "dispatch_id": dispatch_id,
            "leg": leg,
            "version": version,
            "status": "ACTIVE",
            "provider": "ORS",
            "profile": "driving-car",
            "origin_latitude": 21.145812345,
            "origin_longitude": 79.088212345,
            "destination_latitude": 21.147123456,
            "destination_longitude": 79.090123456,
            "distance_m": 350.75,
            "duration_seconds": 90.5,
            "geometry": geometry,
            "navigation_steps": steps,
            "origin_gps_sequence": "1",
            "origin_tracking_session_id": new_session_id,
            "reroute_reason": "INITIAL_ROUTE",
            "created_at": utc_now(),
            "expires_at": utc_now() + timedelta(hours=1),
        }

        values.update(changes)

        return Route(**values)

    with factory() as db:

        route = make_route()

        db.add(route)
        db.flush()

        route_id = route.id

        db.commit()

    check(
        "Initial route persisted",
        route_id > 0,
    )

    with factory() as db:

        route = db.get(Route, route_id)

        check(
            "Route geometry JSON preserved",
            route.geometry == geometry,
        )

        check(
            "Navigation instructions preserved",
            route.navigation_steps == steps,
        )

        check(
            "Route coordinate precision preserved",
            abs(
                route.origin_latitude
                - 21.145812345
            ) < 1e-9,
        )

        check(
            "Distance and duration preserved",
            route.distance_m == 350.75
            and route.duration_seconds == 90.5,
        )

        check(
            "Route GPS provenance preserved",
            route.origin_tracking_session_id
            == new_session_id
            and route.origin_gps_sequence == "1",
        )

    def reject_route(label, route, code):

        with factory() as db:

            db.add(route)

            try:

                db.commit()

            except IntegrityError as exc:

                db.rollback()

                check(
                    label,
                    exc.orig.args[0] == code,
                )

                return

            raise AssertionError(label)

    reject_route(
        "Duplicate route version rejected",
        make_route(),
        1062,
    )

    reject_route(
        "Unknown dispatch rejected",
        make_route(dispatch_id=999999),
        1452,
    )

    reject_route(
        "Unknown previous route rejected",
        make_route(
            version=2,
            previous_route_id=999999,
        ),
        1452,
    )

    with factory() as db:

        route = db.get(Route, route_id)

        route.status = "SUPERSEDED"
        route.superseded_at = utc_now()

        replacement = make_route(
            version=2,
            previous_route_id=route_id,
            reroute_reason="OFF_ROUTE",
            distance_m=420.5,
            duration_seconds=110.0,
        )

        db.add(replacement)
        db.flush()

        replacement_id = replacement.id

        db.commit()

    with factory() as db:

        old_route = db.get(Route, route_id)

        new_route = db.get(
            Route, replacement_id
        )

        check(
            "Previous route preserved",
            old_route.status == "SUPERSEDED"
            and old_route.geometry == geometry,
        )

        check(
            "New route version linked correctly",
            new_route.version == 2
            and new_route.previous_route_id
            == route_id,
        )

        check(
            "Active route version stored",
            new_route.status == "ACTIVE",
        )

    with factory() as db:

        db.add(
            make_route(
                leg="TO_HOSPITAL",
                version=1,
            )
        )

        db.commit()

    with factory() as db:

        check(
            "Two independent route legs supported",
            db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                status="ACTIVE",
            ).count() == 2,
        )

        check(
            "Victim route versions preserved",
            db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg="TO_VICTIM",
            ).count() == 2,
        )

    # Test atomic rollback when route replacement fails.

    with factory() as db:

        current = db.get(
            Route, replacement_id
        )

        current.status = "SUPERSEDED"

        db.add(
            make_route(
                version=2,
                previous_route_id=replacement_id,
            )
        )

        try:

            db.commit()

            raise AssertionError(
                "Duplicate route unexpectedly accepted"
            )

        except IntegrityError:

            db.rollback()

    with factory() as db:

        check(
            "Failed rerouting preserves active route",
            db.get(
                Route, replacement_id
            ).status == "ACTIVE",
        )

        check(
            "Failed rerouting creates no extra record",
            db.query(Route).count() == 3,
        )

        check(
            "Route operations preserve rescue reservation",
            db.get(
                Reservation, dispatch_id
            ) is not None,
        )

    check(
        "Production dispatch remains disabled",
        ambulance_dispatch.gps_ready(
            None, None, None
        ) is False,
    )


    from dataclasses import replace

    from app.services.ambulance_route_store import persist_route

    from app.services.ambulance_routing import build_route_request

    from app.services.road_routing import Unavailable

    from app.models import Hospital

    previous_checks = len(passed)

    timestamp = base_time + timedelta(seconds=106)

    with factory() as db:

        incident_dispatch = db.get(
            Dispatch, dispatch_id
        )

        current_gps = db.get(Latest, 1)

        receiving = db.get(
            Hospital,
            incident_dispatch.receiving_hospital_id,
        )

        request = build_route_request(
            incident_dispatch,
            current_gps,
            receiving,
            timestamp,
        )

    values = {

        "dispatch_id": request.dispatch_id,

        "leg": request.leg,

        "provider": "ORS",

        "profile": "driving-car",

        "origin_latitude": request.origin.latitude,

        "origin_longitude": request.origin.longitude,

        "destination_latitude": request.destination.latitude,

        "destination_longitude": request.destination.longitude,

        "distance_m": max(
            100,
            request.origin.separation(
                request.destination
            ) + 20,
        ),

        "duration_seconds": 120,

        "geometry": [
            [
                request.origin.longitude,
                request.origin.latitude,
            ],
            [
                request.destination.longitude,
                request.destination.latitude,
            ],
        ],

        "navigation_steps": None,

        "origin_gps_sequence": str(
            request.gps_sequence
        ),

        "origin_tracking_session_id": (
            request.tracking_session_id
        ),

        "created_at": timestamp,

        "expires_at": timestamp + timedelta(hours=1),

        "provider_metadata": {
            "live_traffic": False,
            "eta_type": "ESTIMATED",
        },
    }

    def rejected(
        label,
        expected,
        route_request=request,
        route_values=None,
        expected_id=replacement_id,
        at=timestamp,
    ):

        with factory() as db:

            try:

                persist_route(
                    db,
                    route_request,
                    values if route_values is None else route_values,
                    expected_id,
                    "OFF_ROUTE",
                    now=at,
                )

            except Unavailable as exc:

                check(
                    label,
                    str(exc) == expected,
                )

                return

        raise AssertionError(label)

    rejected(
        "Changed dispatch revision rejected",
        "dispatch_changed",
        route_request=replace(
            request,
            dispatch_revision=request.dispatch_revision + 1,
        ),
    )

    rejected(
        "Changed tracking session rejected",
        "gps_session_changed",
        route_request=replace(
            request,
            tracking_session_id="invalid-session",
        ),
    )

    rejected(
        "Concurrent route replacement conflict rejected",
        "route_version_changed",
        expected_id=999999,
    )

    rejected(
        "Expired route result rejected",
        "route_expired",
        route_values=dict(
            values,
            expires_at=timestamp - timedelta(seconds=1),
        ),
    )

    rejected(
        "Wrong dispatch route result rejected",
        "route_identity_mismatch",
        route_values=dict(
            values,
            dispatch_id=999999,
        ),
    )

    rejected(
        "Stale GPS cannot commit provider response",
        "gps_stale",
        at=timestamp + timedelta(seconds=30),
    )

    with factory() as db:

        check(
            "Rejected route writes preserve current route",
            db.get(
                Route, replacement_id
            ).status == "ACTIVE",
        )

        check(
            "Rejected route writes create no records",
            db.query(Route).count() == 3,
        )

    with factory() as db:

        result = persist_route(
            db,
            request,
            values,
            replacement_id,
            "OFF_ROUTE",
            now=timestamp,
        )

    new_route_id = result["route_id"]

    check(
        "Atomic route replacement successful",
        result["version"] == 3,
    )

    with factory() as db:

        check(
            "Previous route superseded",
            db.get(
                Route, replacement_id
            ).status == "SUPERSEDED",
        )

        check(
            "New route becomes active",
            db.get(
                Route, new_route_id
            ).status == "ACTIVE",
        )

        check(
            "Single active route for victim leg",
            db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg="TO_VICTIM",
                status="ACTIVE",
            ).count() == 1,
        )

        check(
            "Independent hospital leg preserved",
            db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg="TO_HOSPITAL",
                status="ACTIVE",
            ).count() == 1,
        )

        check(
            "Route version chain preserved",
            db.get(
                Route, new_route_id
            ).previous_route_id == replacement_id,
        )

        check(
            "Active rescue reservation preserved",
            db.get(
                Reservation, dispatch_id
            ) is not None,
        )

    rejected(
        "Late provider response cannot overwrite newer route",
        "route_version_changed",
        expected_id=replacement_id,
    )

    with factory() as db:

        check(
            "Duplicate replacement creates no additional route",
            db.query(Route).count() == 4,
        )


    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from collections import Counter
    from copy import deepcopy
    from sqlalchemy.exc import OperationalError

    previous_checks = len(passed)

    workers = 10

    barrier = Barrier(workers, timeout=30)

    def concurrent_replace(worker_id):

        with factory() as db:

            barrier.wait()

            try:

                result = persist_route(
                    db,
                    request,
                    deepcopy(values),
                    new_route_id,
                    "OFF_ROUTE",
                    now=timestamp,
                )

                return (
                    "COMMITTED",
                    result["route_id"],
                )

            except Unavailable as exc:

                db.rollback()

                return (
                    str(exc),
                    None,
                )

            except OperationalError as exc:

                db.rollback()

                return (
                    f"DATABASE_ERROR_{exc.orig.args[0]}",
                    None,
                )

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        results = list(
            executor.map(
                concurrent_replace,
                range(workers),
            )
        )

    outcomes = Counter(
        item[0] for item in results
    )

    print("Concurrent workers:", workers)
    print("Transaction outcomes:", dict(outcomes))

    check(
        "All concurrent requests returned",
        len(results) == workers,
    )

    check(
        "Exactly one route replacement committed",
        outcomes["COMMITTED"] == 1,
    )

    check(
        "Nine outdated replacements rejected",
        outcomes["route_version_changed"] == 9,
    )

    winner_id = next(
        route_id
        for status, route_id in results
        if status == "COMMITTED"
    )

    with factory() as db:

        winner = db.get(Route, winner_id)

        check(
            "Winning route version incremented once",
            winner.version == 4,
        )

        check(
            "Winning route is active",
            winner.status == "ACTIVE",
        )

        check(
            "Previous route superseded atomically",
            db.get(
                Route, new_route_id
            ).status == "SUPERSEDED",
        )

        check(
            "Exactly one active victim route",
            db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg="TO_VICTIM",
                status="ACTIVE",
            ).count() == 1,
        )

        check(
            "Hospital route unaffected by race",
            db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg="TO_HOSPITAL",
                status="ACTIVE",
            ).count() == 1,
        )

        check(
            "No orphan route records created",
            db.query(Route).count() == 5,
        )

        check(
            "Route history chain remains valid",
            winner.previous_route_id == new_route_id,
        )

        check(
            "Active ambulance reservation preserved",
            db.get(
                Reservation, dispatch_id
            ) is not None,
        )

        versions = [
            row.version
            for row in db.query(Route).filter_by(
                dispatch_id=dispatch_id,
                leg="TO_VICTIM",
            ).order_by(
                Route.version
            ).all()
        ]

        check(
            "Route version sequence has no gaps",
            versions == [1, 2, 3, 4],
        )


    from app.models import AmbulanceRouteState as State

    from app.services.ambulance_route_coordination import (
        acquire_route_lease,
        finish_route_lease,
        verify_locked_lease,
        lock_state,
        read_decision_state,
        write_decision_state,
    )

    from app.services.ambulance_reroute import RerouteState

    previous_checks = len(passed)

    lease_time = timestamp + timedelta(seconds=60)

    leg = "TO_VICTIM"

    with factory() as db:

        inspector = inspect(db.get_bind())

        check(
            "Route coordination table exists",
            "ambulance_route_states"
            in inspector.get_table_names(),
        )

        check(
            "Route coordination foreign keys verified",
            len(
                inspector.get_foreign_keys(
                    "ambulance_route_states"
                )
            ) == 2,
        )

        check(
            "Composite routing state primary key verified",
            set(
                inspector.get_pk_constraint(
                    "ambulance_route_states"
                )["constrained_columns"]
            ) == {"dispatch_id", "leg"},
        )

    workers = 10

    lease_barrier = Barrier(
        workers,
        timeout=30,
    )

    def acquire_concurrently(worker_id):

        with factory() as db:

            lease_barrier.wait()

            return acquire_route_lease(
                db,
                dispatch_id,
                leg,
                now=lease_time,
            )

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        leases = list(
            executor.map(
                acquire_concurrently,
                range(workers),
            )
        )

    acquired = [
        item for item in leases
        if item.acquired
    ]

    blocked = [
        item for item in leases
        if not item.acquired
    ]

    check(
        "Exactly one worker acquires routing lease",
        len(acquired) == 1,
    )

    check(
        "Nine concurrent workers blocked",
        len(blocked) == 9,
    )

    check(
        "Blocked workers cannot initiate provider request",
        all(
            item.reason == "REQUEST_IN_PROGRESS"
            and item.token is None
            for item in blocked
        ),
    )

    first_token = acquired[0].token

    with factory() as db:

        check(
            "Only one coordination state created",
            db.query(State).count() == 1,
        )

        row = db.get(
            State,
            (dispatch_id, leg),
        )

        check(
            "Winning lease token persisted",
            row.lease_token == first_token,
        )

        check(
            "Lease expiry persisted",
            row.lease_expires_at
            == lease_time + timedelta(seconds=30),
        )

        check(
            "Attempt timestamp persisted",
            row.last_attempt_at == lease_time,
        )

    with factory() as db:

        with db.begin():

            check(
                "Valid lease accepted",
                verify_locked_lease(
                    db,
                    dispatch_id,
                    leg,
                    first_token,
                    lease_time + timedelta(seconds=1),
                ),
            )

            check(
                "Invalid lease token rejected",
                not verify_locked_lease(
                    db,
                    dispatch_id,
                    leg,
                    "wrong-token",
                    lease_time + timedelta(seconds=1),
                ),
            )

            check(
                "Expired lease rejected",
                not verify_locked_lease(
                    db,
                    dispatch_id,
                    leg,
                    first_token,
                    lease_time + timedelta(seconds=30),
                ),
            )

    with factory() as db:

        check(
            "Wrong token cannot release active lease",
            not finish_route_lease(
                db,
                dispatch_id,
                leg,
                "wrong-token",
                "FAILED",
            ),
        )

    with factory() as db:

        check(
            "Valid worker can finish failed request",
            finish_route_lease(
                db,
                dispatch_id,
                leg,
                first_token,
                "PROVIDER_FAILED",
            ),
        )

    with factory() as db:

        row = db.get(
            State,
            (dispatch_id, leg),
        )

        check(
            "Failed provider request releases lease",
            row.lease_token is None
            and row.lease_expires_at is None,
        )

        check(
            "Provider failure outcome preserved",
            row.last_result == "PROVIDER_FAILED",
        )

        check(
            "Provider failure does not reset cooldown",
            row.last_attempt_at == lease_time,
        )

    with factory() as db:

        result = acquire_route_lease(
            db,
            dispatch_id,
            leg,
            now=lease_time + timedelta(seconds=15),
        )

        check(
            "Retry blocked during cooldown",
            not result.acquired
            and result.reason == "REROUTE_COOLDOWN",
        )

    with factory() as db:

        result = acquire_route_lease(
            db,
            dispatch_id,
            leg,
            now=lease_time + timedelta(seconds=30),
        )

        check(
            "Retry allowed after cooldown",
            result.acquired,
        )

        second_token = result.token

    # Simulate worker crash:
    # Do not finish the second worker's lease.

    with factory() as db:

        result = acquire_route_lease(
            db,
            dispatch_id,
            leg,
            now=lease_time + timedelta(seconds=45),
        )

        check(
            "Crash lease protected before expiry",
            not result.acquired
            and result.reason == "REQUEST_IN_PROGRESS",
        )

    with factory() as db:

        result = acquire_route_lease(
            db,
            dispatch_id,
            leg,
            now=lease_time + timedelta(seconds=61),
        )

        check(
            "Expired crash lease recovered",
            result.acquired,
        )

        third_token = result.token

        check(
            "Recovery generates new lease identity",
            third_token != second_token,
        )

    with factory() as db:

        check(
            "Old worker cannot release replacement lease",
            not finish_route_lease(
                db,
                dispatch_id,
                leg,
                second_token,
                "LATE_RESULT",
            ),
        )

    with factory() as db:

        with db.begin():

            check(
                "Old worker lease no longer valid",
                not verify_locked_lease(
                    db,
                    dispatch_id,
                    leg,
                    second_token,
                    lease_time + timedelta(seconds=62),
                ),
            )

            check(
                "Recovered worker lease valid",
                verify_locked_lease(
                    db,
                    dispatch_id,
                    leg,
                    third_token,
                    lease_time + timedelta(seconds=62),
                ),
            )

    with factory() as db:

        check(
            "Recovered worker can finish request",
            finish_route_lease(
                db,
                dispatch_id,
                leg,
                third_token,
                "ROUTE_SAVED",
            ),
        )

    with factory() as db:

        with db.begin():

            row = lock_state(
                db,
                dispatch_id,
                leg,
            )

            saved_state = RerouteState(

                route_id=winner_id,

                tracking_session_id=(
                    request.tracking_session_id
                ),

                last_sequence=100,

                last_captured_at=lease_time,

                consecutive_deviations=2,

                previous_travelled_m=200.5,

                last_attempt_at=(
                    lease_time + timedelta(seconds=61)
                ),
            )

            write_decision_state(
                row,
                saved_state,
            )

    # New database session simulates another worker
    # reading state after a process restart.

    with factory() as db:

        row = db.get(
            State,
            (dispatch_id, leg),
        )

        restored = read_decision_state(row)

        check(
            "Persistent deviation count restored",
            restored.consecutive_deviations == 2,
        )

        check(
            "Persistent GPS sequence restored",
            restored.last_sequence == 100,
        )

        check(
            "Persistent route progress restored",
            restored.previous_travelled_m == 200.5,
        )

        check(
            "Persistent route identity restored",
            restored.route_id == winner_id,
        )

        check(
            "Persistent tracking session restored",
            restored.tracking_session_id
            == request.tracking_session_id,
        )

    with factory() as db:

        result = acquire_route_lease(
            db,
            dispatch_id,
            "TO_HOSPITAL",
            now=lease_time,
        )

        check(
            "Wrong navigation phase blocks hospital leg",
            not result.acquired
            and result.reason == "RESCUE_UNAVAILABLE",
        )

    with factory() as db:

        result = acquire_route_lease(
            db,
            999999,
            leg,
            now=lease_time,
        )

        check(
            "Unknown rescue cannot acquire lease",
            not result.acquired,
        )

    with factory() as db:

        check(
            "Coordination preserves active rescue",
            db.get(
                Reservation, dispatch_id
            ) is not None,
        )

        check(
            "Coordination creates no duplicate routes",
            db.query(Route).count() == 5,
        )

    print("\n=== FINAL RESULT ===")
    print("Existing checks:", previous_checks)
    print("New coordination checks:", len(passed) - previous_checks)
    print("Total checks:", len(passed))
    print("Failed checks: 0")
    print("ROUTE COORDINATION TEST: PASS")
    print("Concurrent workers:", workers)
    print("Leases acquired:", len(acquired))
    print("Workers blocked:", len(blocked))
    print("Database engine: Private MySQL")
    print("External ORS requests: 0")
    print("Live TiDB modified: NO")
