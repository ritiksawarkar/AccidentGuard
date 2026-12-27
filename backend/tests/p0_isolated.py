"""Run as a standalone script with -I -B. No application startup or configured services."""
if __name__ != "__main__":
    raise RuntimeError("Use a separate Python process")

import asyncio
import json
import secrets
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, Session
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def stub(name, **attrs):
    module = ModuleType(name)
    vars(module).update(attrs)
    sys.modules[name] = module


Base = declarative_base()
push, rooms = Mock(), Mock()
stub("app.database", Base=Base, get_db=lambda: None)
stub("app.dependencies", get_current_user=lambda: None, get_current_hospital=lambda: None)
stub("app.utils.security", hash_password=Mock(), verify_password=Mock(), create_access_token=Mock())
stub("app.services.notification_service", NotificationService=push)
stub("app.services.livekit_service", livekit_service=rooms)
stub("app.config", settings=Mock(LIVEKIT_URL="wss://invalid.example"))
from app.models import (User, Vehicle, Hospital, EmergencyContact, Notification,
                        HospitalEmergencyAlert, EmergencyCallSession, Accident)
from app.routers import accidents, hospitals, calls, sensors, gps
from app.schemas.accident import AccidentCreate
from app.schemas.sensor import SensorCreate, VehicleTelemetryCreate
from app.schemas.hospital import (AmbulanceDispatch, HospitalFleetUpdate,
                                   EmergencyAlertResponse, HospitalResponse, HospitalRegister)
from app.schemas.gps import GpsCreate
from fastapi import HTTPException


def data(response):
    return json.loads(response.body)["data"]


class P0(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(engine)
        db = self.db = Session(engine)
        self.addCleanup(engine.dispose)
        self.addCleanup(db.close)
        push.reset_mock()
        rooms.reset_mock()
        push.send_fcm_notification.return_value = True
        push.send_accident_alert.return_value = True
        push.send_accident_cancellation.return_value = True
        rooms.generate_token.return_value = "unit-test"
        self.user, self.other = [User(full_name=str(i), email=str(i), phone_number=str(i),
                                      password_hash="", fcm_token=str(i)) for i in (1, 2)]
        self.h, self.second = [Hospital(name=str(i), email=str(i), address="", password_hash="",
                                         phone_number=str(i), available_ambulances=2,
                                         total_ambulances=2) for i in (1, 2)]
        db.add_all([self.user, self.other, self.h, self.second])
        db.flush()
        self.vehicle = Vehicle(user_id=self.user.id, name="Unit", vehicle_number="Test")
        db.add(self.vehicle)
        db.commit()
        self.req = AccidentCreate(vehicle_id=self.vehicle.id, request_id="a"*32)
        self.dispatch = AmbulanceDispatch(ambulance_number="A1", driver_name="Test",
                                           driver_phone="1234567890")

    def contact(self, status="ACCEPTED"):
        self.db.add(EmergencyContact(user_id=self.user.id, contact_user_id=self.other.id,
                                     name="Contact", phone_number="2", status=status))
        self.db.commit()

    def report(self):
        return data(accidents.record_accident(self.req, self.user, self.db))

    def test_nullable_and_replay(self):
        from app.models.call import CallWork
        self.contact("PENDING")
        incident = self.report()
        self.assertEqual(incident["status"], "pending")
        self.assertEqual(incident["id"], self.report()["id"])
        self.assertEqual(self.db.query(Accident).count(), 1)
        self.assertIsNone(incident["impact_g"])
        self.assertIsNone(incident["latitude"])
        self.assertIsNone(incident["call_session_id"])
        self.assertEqual(incident["call_status"], "ALL_CONTACTS_UNREACHABLE")
        notice = self.db.query(Notification).one()
        self.assertEqual(notice.status, "unavailable")
        self.assertIsNone(notice.sent_at)
        self.assertEqual(self.db.query(CallWork).filter_by(event="INVITATION").count(), 0)
        rooms.generate_token.assert_not_called()
        push.send_accident_alert.assert_not_called()

    def test_cancel(self):
        from app.models.call import CallDevice, CallWork
        import hashlib

        self.contact()
        self.db.query(EmergencyContact).one().paired_at = datetime.utcnow()
        token = "isolated-responder"
        self.db.add(CallDevice(
            installation="fixture-device",
            user_id=self.other.id,
            login="fixture-login",
            token=token,
            token_digest=hashlib.sha256(token.encode()).hexdigest(),
            expires=datetime.utcnow()+timedelta(hours=1)
        ))
        self.db.commit()

        incident = self.report()
        sid = incident["call_session_id"]
        self.assertIsNotNone(sid)

        cancel = accidents.cancel_accident_alert
        self.assertEqual(cancel(incident["id"], self.other, self.db).status_code, 404)

        for _ in range(2):
            self.assertEqual(data(cancel(incident["id"], self.user, self.db))["status"], "cancelled")

        call = self.db.query(EmergencyCallSession).one()
        self.assertEqual(call.status, "CANCELLED")
        self.assertIsNotNone(call.ended_at)
        self.assertEqual(self.db.query(CallWork).filter_by(session_id=sid, event="CLOSE_ROOM").count(), 1)
        self.assertEqual(self.db.query(CallWork).filter_by(session_id=sid, event="CANCELLED", user_id=self.other.id).count(), 1)
        push.send_accident_alert.assert_not_called()
        self.assertEqual(hospitals.dispatch_ambulance(1, self.dispatch, self.h, self.db).status_code, 409)

    def test_provider_rejection(self):
        from app.models.call import CallDevice, CallWork
        from app.services import call_worker
        from sqlalchemy.orm import sessionmaker
        import hashlib

        self.contact()
        self.db.query(EmergencyContact).one().paired_at = datetime.utcnow()
        token = "isolated-invalid-device"

        self.db.add(CallDevice(
            installation="fixture-invalid",
            user_id=self.other.id,
            login="fixture-login",
            token=token,
            token_digest=hashlib.sha256(token.encode()).hexdigest(),
            expires=datetime.utcnow()+timedelta(hours=1)
        ))
        self.db.commit()

        incident = self.report()
        self.assertNotIn("livekit_token", incident)
        sid = incident["call_session_id"]
        self.assertIsNotNone(sid)

        factory = sessionmaker(bind=self.db.get_bind())
        self.db.commit()

        leases = call_worker.claim(factory)

        for key in leases:
            args = call_worker.prepare(factory, key)
            if args and args[0] == "push":
                call_worker.finish(factory, key, "invalid", args[1])
            else:
                call_worker.finish(factory, key, "skipped")

        self.db.expire_all()

        self.assertEqual(self.db.query(EmergencyCallSession).one().status, "ALL_CONTACTS_UNREACHABLE")
        self.assertEqual(self.db.query(Accident).one().status, "pending")
        self.assertEqual(self.db.query(CallDevice).filter_by(user_id=self.other.id).count(), 0)

        notices = self.db.query(Notification).all()
        self.assertTrue(notices)
        self.assertTrue(all(n.status != "provider_accepted" and n.sent_at is None for n in notices))
        rooms.generate_token.assert_not_called()

    def test_terminal_call_cleanup(self):
        from app.models.call import CallWork

        self.report()
        session = self.db.query(EmergencyCallSession).one()

        for status in ("ALL_CONTACTS_UNREACHABLE", "ENDED", "CANCELLED", "FAILED", "EXPIRED"):
            session.status = status
            self.db.commit()

            ended_at = session.ended_at
            revision = session.revision
            before = self.db.query(CallWork).count()

            reply = calls.end_call(session.id, self.user, self.db)
            self.assertEqual(data(reply)["status"], status)

            self.db.refresh(session)
            self.assertEqual(session.status, status)
            self.assertEqual(session.ended_at, ended_at)
            self.assertEqual(session.revision, revision)
            self.assertEqual(self.db.query(CallWork).count(), before)

        rooms.remove_participant.assert_not_called()
        push.send_call_ended_notification.assert_not_called()

    def test_fleet_availability(self):
        values = dict(name="Unit", email="unit@example.org", phone_number="1", address="Test",
                      city="Test", latitude=0, longitude=0, total_ambulances=2)
        values["password"] = secrets.token_urlsafe(18)
        self.assertIsNone(HospitalRegister(**values).available_ambulances)
        self.assertEqual(HospitalRegister(**values, available_ambulances=0).available_ambulances, 0)
        with self.assertRaises(ValidationError):
            HospitalRegister(**values, available_ambulances=3)
        self.report()
        self.h.available_ambulances = None
        self.db.commit()
        self.assertEqual(hospitals.dispatch_ambulance(1, self.dispatch, self.h, self.db).status_code, 409)

    def test_legacy_incident_without_timestamps(self):
        event = self.report()
        incident = self.db.get(Accident, event["id"])
        incident.status = "emergency_sent"
        incident.timestamp = None
        self.db.get(HospitalEmergencyAlert, 1).created_at = None
        self.db.commit()
        self.assertIsNone(data(accidents.get_accident_detail(event["id"], self.user, self.db))["timestamp"])
        alert = data(hospitals.get_alert_detail(1, self.h, self.db))
        self.assertIsNone(EmergencyAlertResponse.model_validate(alert).created_at)
        self.assertEqual(hospitals.dispatch_ambulance(1, self.dispatch, self.h, self.db).status_code, 200)

    def test_dispatch_and_admit(self):
        event = self.report()
        dispatch = hospitals.dispatch_ambulance
        self.assertEqual(dispatch(1, self.dispatch, self.second, self.db).status_code, 404)
        self.assertIsNone(data(dispatch(1, self.dispatch, self.h, self.db))["eta_minutes"])
        self.assertEqual(dispatch(1, self.dispatch, self.h, self.db).status_code, 409)
        self.assertEqual(dispatch(2, self.dispatch, self.second, self.db).status_code, 409)
        self.assertEqual(self.h.available_ambulances, 1)
        self.assertEqual(data(accidents.get_accident_detail(event["id"], self.user, self.db))["ambulance_number"], "A1")
        for _ in range(2):
            self.assertEqual(data(hospitals.admit_patient(1, None, self.h, self.db))["status"], "ADMITTED")
        self.assertEqual(self.h.available_ambulances, 2)

    def test_capacity_conflict_and_cancel_after_dispatch(self):
        event = self.report()
        self.h.available_ambulances = 0
        self.db.commit()
        dispatch = hospitals.dispatch_ambulance
        self.assertEqual(dispatch(1, self.dispatch, self.h, self.db).status_code, 409)
        self.h.available_ambulances = 2
        self.db.commit()
        self.assertEqual(dispatch(1, self.dispatch, self.h, self.db).status_code, 200)
        self.req.request_id = "b"*32
        self.report()
        self.assertEqual(dispatch(3, self.dispatch, self.h, self.db).status_code, 409)
        accidents.cancel_accident_alert(event["id"], self.user, self.db)
        self.assertEqual(hospitals.admit_patient(1, None, self.h, self.db).status_code, 409)
        self.assertEqual(self.h.available_ambulances, 2)

    def test_stale_and_missing_measurements(self):
        from app.models import GpsLocation, SensorReading
        payload = VehicleTelemetryCreate(distance=0, impact_g=0, gyroscope_rad_s=0,
                                         latitude=0, longitude=0)
        sensors.record_vehicle_telemetry(1, payload, self.user, self.db)
        self.assertIsNone(data(gps.get_latest_location(1, self.user, self.db))["speed"])
        for model in (GpsLocation, SensorReading):
            self.db.query(model).one().timestamp = datetime.utcnow() - timedelta(hours=1)
        self.db.commit()
        self.assertEqual(gps.get_latest_location(1, self.user, self.db).status_code, 404)
        self.assertEqual(sensors.get_latest_sensor_reading(1, self.user, self.db).status_code, 404)

    def test_http_dispatch_requires_body(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app = FastAPI()
        app.include_router(hospitals.router)
        with TestClient(app) as client:
            for body in (None, {}):
                self.assertEqual(client.post("/api/hospitals/alerts/1/dispatch", json=body).status_code, 422)

    def test_validation(self):
        for model, values in [
            (SensorCreate, dict(vehicle_id=1, obstacle_distance=-1, acceleration_g=-1, gyroscope_rad_s=-1)),
            (VehicleTelemetryCreate, dict(distance=0, impact_g=0, gyroscope_rad_s=0, speed=1)),
            (AmbulanceDispatch, dict(ambulance_number=" ", driver_name=" ", driver_phone=" ")),
            (HospitalFleetUpdate, dict(total_ambulances=-1)),
            (AccidentCreate, dict(vehicle_id=1, latitude=1)),
            (GpsCreate, dict(vehicle_id=1, latitude=91, longitude=0)),
        ]:
            with self.subTest(model=model), self.assertRaises(ValidationError):
                model(**values)
        self.report()
        alert = data(hospitals.get_alert_detail(1, self.h, self.db))
        self.assertIsNone(EmergencyAlertResponse.model_validate(alert).longitude)
        self.h.available_ambulances = self.h.total_ambulances = None
        self.assertIsNone(HospitalResponse.model_validate(self.h).city)

    def test_zero_and_ownership(self):
        payload = VehicleTelemetryCreate(distance=0, impact_g=0, gyroscope_rad_s=0,
                                         latitude=0, longitude=0, speed=0)
        self.assertEqual(sensors.record_vehicle_telemetry(1, payload, self.other, self.db).status_code, 404)
        sensors.record_vehicle_telemetry(1, payload, self.user, self.db)
        fix = data(gps.get_latest_location(1, self.user, self.db))
        self.assertEqual((fix["latitude"], fix["longitude"], fix["speed"]), (0, 0, 0))


unittest.main(verbosity=2)
