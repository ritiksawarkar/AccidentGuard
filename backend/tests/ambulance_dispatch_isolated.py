import sys
import tempfile
import threading

from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from emergency_isolation import private_mysql, isolated_database
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, OperationalError

names = {
    "ambulance_dispatches",
    "ambulance_active_reservations",
    "ambulance_status_history",
}

with tempfile.TemporaryDirectory(prefix="ag-dispatch-") as tmp:
    with private_mysql(Path(tmp)) as engine:

        assert engine.url.host == "127.0.0.1"
        assert engine.url.database.startswith("agtest_")

        module = isolated_database(engine)

        from app.models import (
            User,
            Hospital,
            Vehicle,
            Accident,
            HospitalEmergencyAlert,
            Ambulance,
            AmbulanceDispatch as Dispatch,
            AmbulanceActiveReservation as Reservation,
            AmbulanceStatusHistory as History,
        )

        existing = [
            t for t in module.Base.metadata.sorted_tables
            if t.name not in names
        ]

        module.Base.metadata.create_all(
            engine, tables=existing
        )

        sql = (
            ROOT / "migrations/ambulance_dispatch_v2.sql"
        ).read_text(encoding="utf-8-sig")

        sql = "\n".join(
            line for line in sql.splitlines()
            if not line.strip().startswith("--")
        )

        with engine.begin() as conn:
            for statement in sql.split(";"):
                if statement.strip():
                    conn.exec_driver_sql(statement.strip())

        assert names.issubset(
            inspect(engine).get_table_names()
        )

        print("PASS: V2 migration executed in private MySQL")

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

            for i in range(1, 11):

                db.add(User(
                    id=i,
                    full_name=f"Test User {i}",
                    email=f"user{i}@example.org",
                    phone_number=f"00000000{i:02d}",
                    password_hash="test-only",
                    is_active=True,
                ))

            db.commit()

            for i in range(1, 11):

                db.add(Ambulance(
                    id=i,
                    hospital_id=1,
                    registration_number=f"TEST{i:03d}",
                    registration_key=f"TEST{i:03d}",
                    ambulance_type="BLS",
                ))

                db.add(Vehicle(
                    id=i,
                    user_id=i,
                    name=f"Test Vehicle {i}",
                    vehicle_number=f"VEHICLE{i}",
                    status="unavailable",
                ))

            db.commit()

            for i in range(1, 11):

                db.add(Accident(
                    id=i,
                    vehicle_id=i,
                    date_str="test",
                    time_str="test",
                    status="reported",
                ))

            db.commit()

            for i in range(1, 11):

                db.add(HospitalEmergencyAlert(
                    id=i,
                    hospital_id=1,
                    accident_id=i,
                    damage_severity="Test",
                    status="PENDING",
                ))

            db.commit()

        def create_dispatch(db, accident, ambulance, driver):

            dispatch = Dispatch(
                accident_id=accident,
                alert_id=accident,
                hospital_id=1,
                receiving_hospital_id=1,
                ambulance_id=ambulance,
                driver_user_id=driver,
                request_id=str(uuid4()),
                status="ASSIGNED",
                revision=1,
            )

            db.add(dispatch)
            db.flush()

            db.add(Reservation(
                dispatch_id=dispatch.id,
                accident_id=accident,
                ambulance_id=ambulance,
                driver_user_id=driver,
            ))

            db.add(History(
                dispatch_id=dispatch.id,
                previous_status=None,
                new_status="ASSIGNED",
                actor_type="HOSPITAL",
                actor_hospital_id=1,
                revision=1,
            ))

            db.flush()

            return dispatch.id

        def run_race(label, cases):

            barrier = threading.Barrier(len(cases))

            with factory() as db:
                before = db.query(Dispatch).count()

            def worker(case):

                barrier.wait(timeout=30)

                with factory() as db:
                    try:

                        dispatch_id = create_dispatch(
                            db, *case
                        )

                        db.commit()

                        return ("SUCCESS", dispatch_id)

                    except IntegrityError as exc:

                        db.rollback()

                        if exc.orig.args[0] != 1062:
                            raise

                        return ("CONFLICT", None)

                    except OperationalError as exc:

                        db.rollback()

                        if exc.orig.args[0] != 1213:
                            raise

                        return ("DEADLOCK_ROLLBACK", None)

            with ThreadPoolExecutor(
                max_workers=len(cases)
            ) as executor:

                results = list(
                    executor.map(worker, cases)
                )

            winners = [
                row for row in results
                if row[0] == "SUCCESS"
            ]

            assert len(winners) == 1, results

            with factory() as db:

                assert db.query(Dispatch).count() == before + 1

                assert db.query(Reservation).count() == 1

                winner = db.get(
                    Dispatch, winners[0][1]
                )

                assert db.query(History).filter_by(
                    dispatch_id=winner.id
                ).count() == 1

                reservation = db.get(
                    Reservation, winner.id
                )

                assert reservation.accident_id == winner.accident_id
                assert reservation.ambulance_id == winner.ambulance_id
                assert reservation.driver_user_id == winner.driver_user_id

                winner.status = "COMPLETED"
                winner.revision = 2

                db.add(History(
                    dispatch_id=winner.id,
                    previous_status="ASSIGNED",
                    new_status="COMPLETED",
                    actor_type="HOSPITAL",
                    actor_hospital_id=1,
                    revision=2,
                ))

                db.delete(reservation)
                db.commit()

                assert db.query(Reservation).count() == 0

            print(
                "PASS:", label,
                "| Requests:", len(cases),
                "| Successful:", len(winners),
                "| Rolled back:", len(cases) - 1,
            )

        run_race(
            "Same accident cannot be reserved twice",
            [(1, i, i) for i in range(1, 11)],
        )

        run_race(
            "Same ambulance cannot be reserved twice",
            [(i, 1, i) for i in range(1, 11)],
        )

        run_race(
            "Same driver cannot be reserved twice",
            [(i, i, 1) for i in range(1, 11)],
        )

        run_race(
            "Same rescue concurrent request protection",
            [(1, 1, 1) for _ in range(10)],
        )

        with factory() as db:

            assert db.query(Dispatch).count() == 4
            assert db.query(History).count() == 8
            assert db.query(Reservation).count() == 0

        print("PASS: Failed transactions left no orphan dispatches")
        print("PASS: Reservation release preserved rescue history")

        with factory() as db:

            dispatch_id = create_dispatch(db, 1, 1, 1)
            db.commit()

            print("PASS: Released resources can be reserved again")

            try:

                db.add(History(
                    dispatch_id=dispatch_id,
                    new_status="ASSIGNED",
                    actor_type="HOSPITAL",
                    actor_hospital_id=1,
                    revision=1,
                ))

                db.commit()

                raise AssertionError(
                    "Duplicate revision was allowed"
                )

            except IntegrityError as exc:

                db.rollback()

                assert exc.orig.args[0] == 1062

                print("PASS: Duplicate lifecycle revision blocked")

            reservation = db.get(
                Reservation, dispatch_id
            )

            reservation.accident_id = 2

            try:

                db.commit()

                raise AssertionError(
                    "Incorrect reservation identity was allowed"
                )

            except IntegrityError as exc:

                db.rollback()

                assert exc.orig.args[0] == 1452

                print("PASS: Incorrect reservation identity blocked")

        print("\n=== FINAL RESULT ===")
        print("Concurrent race groups: 4")
        print("Concurrent transaction attempts: 40")
        print("Successful race transactions: 4")
        print("Rolled back race transactions: 36")
        print("DISPATCH DATABASE TEST: PASS")
        print("Live TiDB modified: NO")

print("PASS: Private MySQL instance cleaned up")
