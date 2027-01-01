"""Run only with python -I -B tests/accident_history_isolated.py [--mysql]."""
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

if __name__ != "__main__" or not sys.flags.isolated:
    raise SystemExit("Use a fresh isolated interpreter")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import emergency_isolation as harness
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.schema import CreateTable

mysql = "--mysql" in sys.argv


def migrate(engine, metadata):
    assert engine.url.host == "127.0.0.1" and engine.url.database.startswith("agtest_")
    from app.models.ambulance_transfer import AmbulancePatientTransfer
    with engine.begin() as db:
        for table in metadata.sorted_tables:
            if table.name != "accidents":
                table.create(db)
                continue
            sql = str(CreateTable(table).compile(engine))
            db.exec_driver_sql("\n".join(line for line in sql.splitlines()
                               if not line.strip().startswith(("event_type ", "reported_cause ", "cancelled_at "))))
            for index in table.indexes:
                index.create(db)
        db.exec_driver_sql("INSERT INTO users(id,full_name,email,phone_number,password_hash) VALUES (99,'Legacy','old@example.org','0','x')")
        db.exec_driver_sql("INSERT INTO vehicles(id,user_id,name,vehicle_number,status) VALUES (99,99,'Legacy','old','unavailable')")
        db.exec_driver_sql("INSERT INTO accidents(id,vehicle_id,date_str,time_str,status) VALUES (99,99,'old','old','cancelled')")
        db.exec_driver_sql((harness.ROOT / "migrations/emergency_history_v1.sql").read_text())
        assert db.exec_driver_sql("SELECT status,event_type,reported_cause,cancelled_at FROM accidents WHERE id=99").one() == ("cancelled", None, None, None)
        print("PASS additive migration preserved legacy record")


with patch.object(harness, "migrate", migrate), harness.isolated(mysql=mysql) as factory:
    from app.database import Base
    from app.models import (User, Vehicle, Accident, HospitalEmergencyAlert as Alert,
                            AmbulanceDispatch, Hospital, Ambulance, Notification)
    from app.models.call import EmergencyCallSession as Call, CallParticipant as Member
    from app.models.ambulance_transfer import AmbulancePatientTransfer
    from app.routers import accidents
    from app.utils.security import create_access_token
    from app.services.accident_history import elapsed, millis

    engine = factory.kw["bind"]
    if not mysql:
        Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(accidents.router)
    client = TestClient(app)
    now = datetime(2026, 3, 14, 23, 59)
    with factory() as db:
        for i in (1, 2, 3):
            db.add(User(id=i, full_name=f"Tester {i}", email=f"test{i}@example.org",
                        phone_number=str(i), password_hash="isolated"))
        db.flush()
        db.add_all([Vehicle(id=1, user_id=1, name="Example vehicle", vehicle_number="QA-101"),
                    Vehicle(id=2, user_id=2, name="Other", vehicle_number="QA-202"),
                    Hospital(id=1, name="Test hospital", address="Test street", phone_number="123",
                             email="testh@example.org", password_hash="isolated")])
        db.flush()
        for i in range(1, 33):
            db.add(Accident(id=i, vehicle_id=2 if i == 32 else 1, timestamp=now - timedelta(days=i // 4),
                            status={1:"cancelled", 2:"patient_admitted", 3:"ambulance_dispatched",
                                    4:"cancelled", 5:"unknown"}.get(i, "pending"),
                            date_str="legacy", time_str="legacy",
                            event_type={2:"automatic", 3:"confirmed_accident", 6:"test", 7:"manual_sos"}.get(i),
                            latitude=21.1 if i == 2 else None, longitude=79.1 if i == 2 else None,
                            impact_g=9 if i == 1 else None))
        db.flush()
        from app.models import HospitalDriverMembership
        db.add(HospitalDriverMembership(user_id=3, hospital_id=1, status="ACCEPTED"))
        for i in (2, 3):
            db.add(Alert(id=i, hospital_id=1, accident_id=i, damage_severity="unknown", created_at=now,
                         status="ADMITTED" if i == 2 else "DISPATCHED", dispatched_at=now,
                         admitted_at=now+timedelta(minutes=9) if i == 2 else None,
                         ambulance_number="QA-2" if i == 2 else "different-unit",
                         driver_name="Authorized driver" if i == 2 else "private-mismatched-driver",
                         driver_phone="private-test-phone", notes="private-test-notes"))
            db.add(Ambulance(id=i, hospital_id=1, registration_number=f"QA-{i}", registration_key=f"QA{i}", ambulance_type="BASIC"))
        db.flush()
        for i in (2, 3, 4):
            db.add(AmbulanceDispatch(id=i, hospital_id=1, receiving_hospital_id=1, alert_id=3 if i==3 else 2,
                    accident_id=3 if i==3 else 2, ambulance_id=3 if i==3 else 2,
                    driver_user_id=3, request_id=f"dispatch{i}", status={2:"COMPLETED",3:"ARRIVED_AT_HOSPITAL",4:"REPLACED"}[i],
                    assigned_at=now, victim_arrived_at=now+timedelta(seconds=2 if i==2 else 75),
                    hospital_arrived_at=now+timedelta(minutes=7) if i != 4 else None,
                    completed_at=now+timedelta(minutes=9) if i==2 else None))
        db.flush()
        db.add(AmbulancePatientTransfer(original_dispatch_id=4, replacement_dispatch_id=2, hospital_id=1,
                replacement_ambulance_id=2, replacement_driver_user_id=3, request_id="transfer", status="COMPLETED",
                original_dispatch_revision=1, transfer_latitude=21.1, transfer_longitude=79.1, location_source="phone",
                assigned_at=now, arrived_at=now+timedelta(minutes=4)))
        db.add(Notification(accident_id=2, status="provider_accepted", sent_at=now, recipient_phone="private-test", message_body="private-test"))
        for i in (1, 2, 3):
            db.add(Call(id=i, accident_id=2 if i < 3 else 3, workflow_slot=f"emergency:{i}", victim_user_id=1,
                        livekit_room_name=f"private-room-{i}", status="ENDED", created_at=now, ended_at=now+timedelta(minutes=1)))
            db.flush()
            db.add(Member(user_id=2 if i == 2 else 1, session_id=i, participant_role="victim", status="DISCONNECTED"))
        db.commit()

    passed = []
    def check(title, ok):
        assert ok, title
        passed.append(title)

    def headers(i, role="user"):
        token = create_access_token(dict(sub=f"test{i}@example.org", role=role, user_id=i))
        return {"Authorization":"Bearer "+token}

    path = "/api/accidents"
    query = path+"/history/search"
    def page(**kwargs):
        response = client.post(query, headers=headers(1), json=kwargs)
        assert response.status_code == 200
        return response.json()["data"]

    def report(i):
        return client.get(f"{path}/{i}/report", headers=headers(1)).json()["data"]

    check("requires auth", client.post(query, json={}).status_code == 401)
    check("hospital denied", client.get(path+"/2/report", headers=headers(1, "hospital")).status_code == 401)
    check("other owner", client.get(path+"/2/report", headers=headers(2)).status_code == 404)
    check("driver denied", client.get(path+"/2/report", headers=headers(3)).status_code == 404)
    check("other vehicle", not page(vehicle_id=2)["rows"])
    check("address search scoped", [x["id"] for x in page(text="cached road", location_ids=[1,32])["rows"]] == [1])
    check("invalid filters", client.post(query, headers=headers(1), json={"kind":"other"}).status_code == 422)
    count = []
    def track(*_):
        count.append(1)
    event.listen(engine, "before_cursor_execute", track)
    first = page()
    event.remove(engine, "before_cursor_execute", track)
    check("bounded query count", len(count) <= 6)
    check("vehicle catalog", [v["id"] for v in first["vehicles"]] == [1])
    check("compact", all(
        not ({"events", "hospitals", "trips", "notices", "calls"} & set(row))
        for row in first["rows"]
    ))
    check("coordinate fields present", all(
        "latitude" in row and "longitude" in row
        for row in first["rows"]
    ))
    check("missing location coordinates hidden", all(
        row["latitude"] is None and row["longitude"] is None
        for row in first["rows"] if not row["location_available"]
    ))
    check("valid coordinate ranges", all(
        isinstance(row["latitude"], (int, float))
        and isinstance(row["longitude"], (int, float))
        and -90 <= row["latitude"] <= 90
        and -180 <= row["longitude"] <= 180
        for row in first["rows"] if row["location_available"]
    ))
    check("foreign record coordinates excluded", all(
        row["id"] != 32 for row in first["rows"]
    ))
    check("paging", first["more"] and len(first["rows"]) == 25)
    second = page(before_id=first["rows"][-1]["id"])
    check("stable cursor", len({x["id"] for x in first["rows"]+second["rows"]}) == 31 and not second["more"])
    check("foreign cursor", not page(before_id=32)["rows"])
    check("vehicle search", len(page(text="ExAmPlE")["rows"]) == 25)
    check("registration", len(page(text="QA-101", kind="accident")["rows"]) == 2)
    check("UTC range", len(page(start_ms=millis(now), end_ms=millis(now)+1)["rows"]) == 3)
    check("expired boundary", not page(end_ms=millis(now), outcome="resolved")["rows"])
    check("manual SOS", page(kind="manual_sos")["rows"][0]["title"] == "Manual SOS request")
    check("explicit test", len(page(kind="test")["rows"]) == 1)
    check("unclassified", report(1)["record"]["title"] == "Emergency assistance request")
    check("cancelled", report(1)["record"]["outcome"] == "cancelled" and not page(kind="false_alarm")["rows"])
    check("missing location", report(1)["latitude"] is None and not report(1)["record"]["location_available"])
    check("no inferred cause", report(1)["cause"] is None)
    check("legacy absent status", report(5)["record"]["outcome"] == "unavailable")
    check("cause ownership", client.patch(path+"/1/cause", headers=headers(2), json={"cause":"collision"}).status_code == 404)
    check("active immutable", client.patch(path+"/3/cause", headers=headers(1), json={"cause":"skid"}).status_code == 409)
    check("false alarm", client.patch(path+"/1/cause", headers=headers(1), json={"cause":"false_alarm"}).status_code == 200
          and len(page(kind="false_alarm", outcome="cancelled")["rows"]) == 1)
    r, active = report(2), report(3)
    check("automatic", r["record"]["title"] == "Possible vehicle accident")
    check("confirmed", active["record"]["title"] == "Confirmed vehicle accident")
    check("no private details", "private-" not in str(r) and "driver_user_id" not in str(r))
    check("only current assignment shows driver", [x["value"] for x in r["trips"] if x["label"] == "Driver"] == ["Authorized driver"])
    check("no mismatched driver", "private-" not in str(active))
    check("dispatch time belongs to original crew", sum(x["label"] == "Initial hospital dispatch" for x in r["trips"]) == 1)
    check("incident and participant", [x["id"] for x in r["calls"]] == [1])
    check("hospital summary", r["record"]["response"] == "Admitted to hospital")
    check("trip summary", active["record"]["response"] == "Reached hospital" and active["record"]["outcome"] == "active")
    check("arrival separate", active["hospital_seconds"] == 420 and active["total_seconds"] is None)
    check("transfer scene excluded", r["arrival_seconds"] == 75 and r["total_seconds"] == 540)
    check("invalid intervals", elapsed(now, now-timedelta(seconds=2)) is None and elapsed(now, None) is None)
    check("notification accepted only", "accepted by notification service" in str(r) and "delivered" not in str(r))
    times = [e["at"] for e in r["events"] if e["at"]]
    check("timeline sorted", times == sorted(times))
    check("cause searchable", client.patch(path+"/2/cause", headers=headers(1), json={"cause":"skid"}).status_code == 200
          and page(text="skid")["rows"][0]["reported"])
    print("PASS",len(passed),"owner report checks", "MySQL" if mysql else "SQLite")
