import sys
import tempfile

from pathlib import Path
from uuid import uuid4
from datetime import timedelta

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from emergency_isolation import private_mysql, isolated_database
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

names = {
    "ambulance_latest_locations",
    "ambulance_locations",
}

passed = []

def check(label, condition):
    assert condition, label
    passed.append(label)
    print("PASS:", label)


with tempfile.TemporaryDirectory(prefix="ag-gps-") as tmp:
    with private_mysql(Path(tmp)) as engine:

        assert engine.url.host == "127.0.0.1"
        assert engine.url.database.startswith("agtest_")

        module = isolated_database(engine)

        from app.models import (
            Hospital,
            User,
            Ambulance,
            AmbulanceLatestLocation as Latest,
            AmbulanceLocation as Location,
        )

        from app.models.ambulance import utc_now

        existing = [
            table
            for table in module.Base.metadata.sorted_tables
            if table.name not in names
        ]

        module.Base.metadata.create_all(
            engine, tables=existing
        )

        sql = (
            ROOT / "migrations/ambulance_gps_v3.sql"
        ).read_text(encoding="utf-8-sig")

        sql = "\n".join(
            line for line in sql.splitlines()
            if not line.strip().startswith("--")
        )

        with engine.begin() as conn:
            for statement in sql.split(";"):
                if statement.strip():
                    conn.exec_driver_sql(statement.strip())

        inspector = inspect(engine)

        check(
            "GPS V3 migration executed",
            names.issubset(inspector.get_table_names())
        )

        for name in names:
            check(
                f"Foreign keys verified: {name}",
                len(inspector.get_foreign_keys(name)) == 3
            )

        factory = module.SessionLocal

        with factory() as db:

            db.add(Hospital(
                id=1,
                name="Isolated Hospital",
                email="hospital@example.org",
                phone_number="0000000000",
                password_hash="test-only",
                address="Isolated",
                is_active=True,
            ))

            db.add(User(
                id=1,
                full_name="Isolated Driver",
                email="driver@example.org",
                phone_number="0000000001",
                password_hash="test-only",
                is_active=True,
            ))

            db.commit()

            db.add(Ambulance(
                id=1,
                hospital_id=1,
                registration_number="TEST001",
                registration_key="TEST001",
                ambulance_type="BLS",
            ))

            db.commit()

        now = utc_now().replace(microsecond=0)
        session_id = str(uuid4())

        def sample(sequence=1, **changes):

            values = {
                "ambulance_id": 1,
                "driver_user_id": 1,
                "dispatch_id": None,
                "tracking_session_id": session_id,
                "sequence_number": sequence,
                "latitude": 21.145812345,
                "longitude": 79.088212345,
                "accuracy_m": 8.5,
                "speed_mps": 12.5,
                "bearing_deg": 180.0,
                "altitude_m": 310.0,
                "captured_at": now,
                "received_at": now,
            }

            values.update(changes)

            return values

        def latest(sequence=1, **changes):

            return Latest(
                **sample(sequence, **changes),
                assignment_started_at=now - timedelta(minutes=1),
                is_mock=False,
            )

        with factory() as db:

            db.add(latest())
            db.add(Location(**sample()))

            db.commit()

        check("Latest and historical GPS saved", True)

        with factory() as db:

            row = db.get(Latest, 1)

            check(
                "Latitude double precision preserved",
                abs(row.latitude - 21.145812345) < 1e-9
            )

            check(
                "Longitude double precision preserved",
                abs(row.longitude - 79.088212345) < 1e-9
            )

            check(
                "Accuracy and speed preserved",
                row.accuracy_m == 8.5
                and row.speed_mps == 12.5
            )

            check(
                "GPS timestamps preserved",
                row.captured_at == now
                and row.received_at == now
            )

            check(
                "Tracking session preserved",
                row.tracking_session_id == session_id
            )

        def rejected(label, obj, expected_code):

            with factory() as db:

                db.add(obj)

                try:

                    db.commit()

                except IntegrityError as exc:

                    db.rollback()

                    assert exc.orig.args[0] == expected_code

                    check(label, True)

                    return

                raise AssertionError(label)

        rejected(
            "Duplicate latest location blocked",
            latest(),
            1062,
        )

        rejected(
            "Duplicate historical sample blocked",
            Location(**sample()),
            1062,
        )

        rejected(
            "Unknown ambulance blocked",
            Location(**sample(2, ambulance_id=99999)),
            1452,
        )

        rejected(
            "Unknown driver blocked",
            Location(**sample(2, driver_user_id=99999)),
            1452,
        )

        rejected(
            "Unknown dispatch blocked",
            Location(**sample(2, dispatch_id=99999)),
            1452,
        )

        with factory() as db:

            row = db.get(Latest, 1)

            row.sequence_number = 2
            row.latitude = 21.146123456
            row.longitude = 79.089123456
            row.captured_at = now + timedelta(seconds=5)
            row.received_at = now + timedelta(seconds=5)

            db.add(Location(**sample(
                2,
                latitude=row.latitude,
                longitude=row.longitude,
                captured_at=row.captured_at,
                received_at=row.received_at,
            )))

            db.commit()

        with factory() as db:

            check(
                "Latest location updated without extra row",
                db.query(Latest).count() == 1
                and db.get(Latest, 1).sequence_number == 2
            )

            check(
                "Historical GPS samples preserved",
                db.query(Location).count() == 2
            )

        with factory() as db:

            row = db.get(Latest, 1)

            row.sequence_number = 999

            db.add(Location(**sample()))

            try:

                db.commit()

                raise AssertionError(
                    "Duplicate sample unexpectedly accepted"
                )

            except IntegrityError:

                db.rollback()

        with factory() as db:

            check(
                "Failed GPS transaction rolled back completely",
                db.get(Latest, 1).sequence_number == 2
                and db.query(Location).count() == 2
            )

        print("\n=== FINAL RESULT ===")
        print("Total checks:", len(passed))
        print("Failed checks: 0")
        print("GPS DATABASE TEST: PASS")
        print("Live TiDB modified: NO")

print("PASS: Private MySQL instance cleaned up")
