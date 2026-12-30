"""Run directly in a fresh process: SQLite memory only; no production configuration.
Uses real ORM models and handover service, with the hospital allowlist stubbed.
Does not test MySQL row lock concurrency or authentication middleware.
"""
import sys
from pathlib import Path
from types import ModuleType
from datetime import datetime, timedelta
from unittest import TestCase, main
from unittest.mock import patch

if __name__ != '__main__':
    raise RuntimeError('Run this isolated self-test directly, not via discovery')
if 'app.database' in sys.modules or 'app.config' in sys.modules:
    raise RuntimeError('Fresh isolated process required')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

engine = create_engine('sqlite+pysqlite:///:memory:')
@event.listens_for(engine, 'connect')
def fk_on(connection, _):
    connection.execute('PRAGMA foreign_keys=ON')

# Never import the real database module or settings.
module = ModuleType('app.database')
module.Base = declarative_base()
module.SessionLocal = sessionmaker(bind=engine, autoflush=False)
sys.modules['app.database'] = module
allowlist = ModuleType('app.routers.ambulance_drivers')
allowlist.hospital_approved = lambda hospital_id: hospital_id == 1
sys.modules['app.routers.ambulance_drivers'] = allowlist

from app.models import (User, Vehicle, Accident, Hospital, HospitalEmergencyAlert,
    Ambulance, AmbulanceDispatch as Dispatch, AmbulanceActiveReservation as Reservation,
    AmbulanceStatusHistory as History, AmbulanceRoute as Route, AmbulanceRouteState as State)
from app.services import ambulance_lifecycle_store as service
from app.services.ambulance_lifecycle import LifecycleError

NOW = datetime(2026,12,31,1,0)
PAST = NOW - timedelta(minutes=10)
GEOMETRY = [[79.0,21.0],[79.001,21.0]]

class HandoverTransactionTests(TestCase):
    def setUp(self):
        module.Base.metadata.create_all(engine)
        with module.SessionLocal.begin() as db:
            db.add(User(id=2, full_name='Fixture driver',email='driver@example.org',
                phone_number='0000000000',password_hash='test-only'))
            db.add(Hospital(id=1,name='Fixture hospital',email='hospital@example.org',
                phone_number='0000000000',password_hash='test-only',address='Fixture',is_active=True))
            db.flush()
            db.add(Vehicle(id=1,user_id=2,name='Fixture vehicle',vehicle_number='TEST'))
            db.add(Ambulance(id=1,hospital_id=1,registration_number='TEST-1',registration_key='TEST1',ambulance_type='BLS'))
            db.flush()
            for i in (1,2):
                db.add(Accident(id=i,vehicle_id=1,date_str='2026-12-31',time_str='00:50',status='ambulance_dispatched'))
            db.flush()
            for i in (1,2):
                db.add(HospitalEmergencyAlert(id=i,hospital_id=1,accident_id=i,status='DISPATCHED',damage_severity='HIGH'))
            db.flush()
            for i in (1,2):
                db.add(Dispatch(id=i,accident_id=i,alert_id=i,hospital_id=1,receiving_hospital_id=1,
                    ambulance_id=1,driver_user_id=2,request_id='fixture-'+str(i),status='HANDOVER_PENDING',revision=7,
                    assigned_at=PAST,accepted_at=PAST,victim_arrived_at=PAST,picked_up_at=PAST,hospital_arrived_at=PAST))
            db.flush()
            db.add(Reservation(dispatch_id=1,accident_id=1,ambulance_id=1,driver_user_id=2))
            for rid,did,leg,ver,status in ((1,1,'TO_VICTIM',1,'ACTIVE'),(2,1,'TO_HOSPITAL',1,'SUPERSEDED'),
                    (3,1,'TO_HOSPITAL',2,'ACTIVE'),(4,2,'TO_HOSPITAL',1,'ACTIVE')):
                db.add(Route(id=rid,dispatch_id=did,leg=leg,version=ver,status=status,
                    origin_latitude=21,origin_longitude=79,destination_latitude=21,destination_longitude=79.001,
                    distance_m=104,duration_seconds=25,geometry=GEOMETRY,created_at=PAST,expires_at=NOW+timedelta(hours=1)))
            db.flush()
            db.add(State(dispatch_id=1,leg='TO_HOSPITAL',route_id=3,lease_token='test-lease',
                lease_expires_at=NOW+timedelta(seconds=20),consecutive_deviations=3,last_result='REQUEST_STARTED'))

    def tearDown(self):
        module.Base.metadata.drop_all(engine)

    def assert_unchanged(self):
        with module.SessionLocal() as db:
            self.assertEqual(db.get(Dispatch,1).status,'HANDOVER_PENDING')
            self.assertEqual(db.get(Dispatch,1).revision,7)
            self.assertIsNotNone(db.get(Reservation,1))
            self.assertEqual(db.get(Route,1).status,'ACTIVE')
            self.assertEqual(db.get(Route,3).status,'ACTIVE')
            self.assertEqual(db.get(State,(1,'TO_HOSPITAL')).lease_token,'test-lease')
            self.assertEqual(db.query(History).count(),0)

    def test_completion_retires_routes_and_releases_reservation(self):
        with module.SessionLocal() as db:
            result=service.confirm_handover(db,1,1,7,now=NOW)
            self.assertEqual(result['status'],'COMPLETED')
            self.assertEqual(result['revision'],8)
            self.assertTrue(result['reservation_released'])
        with module.SessionLocal() as db:
            self.assertIsNone(db.get(Reservation,1))
            self.assertEqual(db.get(Accident,1).status,'patient_admitted')
            self.assertEqual(db.get(HospitalEmergencyAlert,1).status,'ADMITTED')
            for rid in (1,3):
                self.assertEqual(db.get(Route,rid).status,'RETIRED')
                self.assertEqual(db.get(Route,rid).superseded_at,NOW)
                self.assertEqual(db.get(Route,rid).geometry,GEOMETRY)
            self.assertEqual(db.get(Route,2).status,'SUPERSEDED')
            self.assertEqual(db.get(Route,4).status,'ACTIVE')
            self.assertEqual(db.query(Route).count(),4)
            state=db.get(State,(1,'TO_HOSPITAL'))
            self.assertIsNone(state.lease_token)
            self.assertEqual(state.last_result,'RESCUE_COMPLETED')
            self.assertEqual(db.query(History).count(),1)
        with module.SessionLocal() as db:
            self.assertTrue(service.confirm_handover(db,1,1,7,now=NOW)['replayed'])
        with module.SessionLocal() as db:
            self.assertEqual(db.query(History).count(),1)

    def test_wrong_revision_does_not_retire(self):
        with module.SessionLocal() as db:
            with self.assertRaises(LifecycleError): service.confirm_handover(db,1,1,6,now=NOW)
        self.assert_unchanged()

    def test_wrong_hospital_does_not_retire(self):
        with module.SessionLocal() as db:
            with self.assertRaises(LifecycleError): service.confirm_handover(db,1,99,7,now=NOW)
        self.assert_unchanged()

    def test_failure_rolls_back_retirement_and_handover(self):
        real=service.retire_completed_routes
        def fail(db,dispatch,ts):
            real(db,dispatch,ts)
            db.flush()
            raise RuntimeError('simulated transaction failure')
        with patch.object(service,'retire_completed_routes',side_effect=fail):
            with module.SessionLocal() as db:
                with self.assertRaises(RuntimeError): service.confirm_handover(db,1,1,7,now=NOW)
        self.assert_unchanged()

if __name__ == '__main__':
    try:
        main(verbosity=2)
    finally:
        engine.dispose()
