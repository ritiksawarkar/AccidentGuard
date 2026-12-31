"""Isolated ORM tests. SQLite verifies policy and persistence, not TiDB locking."""
import sys, types, unittest
from datetime import datetime, timedelta
from uuid import uuid4
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base, sessionmaker


def suite():
    fake = types.ModuleType("app.database"); fake.Base = declarative_base(); sys.modules["app.database"] = fake
    from app.models import User, Vehicle, Accident, EmergencyContact
    from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallDevice, CallWork, RevokedLogin
    from app.services import call_callback_service as cb, call_history_service as h
    from app.services.call_orchestration_service import CallOrchestrationService as orchestration, eligible, expire, remove_consent, callback_allowed, close

    class Tests(unittest.TestCase):
        def setUp(self):
            self.engine=create_engine('sqlite:///:memory:'); fake.Base.metadata.create_all(self.engine)
            self.db=sessionmaker(bind=self.engine)(); self.now=datetime.utcnow()
            self.db.add_all(User(id=i, full_name=f'U{i}', email=f'u{i}@example.invalid', phone_number=str(i), password_hash='fixture') for i in range(1,5))
            self.db.add(Vehicle(id=1,user_id=1,name='test',vehicle_number='TEST')); self.db.flush()
            self.db.add(Accident(id=1,vehicle_id=1,date_str='2026-01-01',time_str='12:00')); self.db.flush()
            self.db.add(Call(id=1,accident_id=1,victim_user_id=1,livekit_room_name='original',status='EXPIRED',ended_at=self.now)); self.db.flush()
            self.db.add_all([Member(session_id=1,user_id=1,participant_role='victim',status='DISCONNECTED'),Member(session_id=1,user_id=2,participant_role='responder',status='MISSED'),Member(session_id=1,user_id=3,participant_role='responder',status='MISSED')])
            self.db.add(EmergencyContact(user_id=1,contact_user_id=2,name='pair',phone_number='2',status='ACCEPTED',paired_at=self.now))
            self.db.commit()
        def tearDown(self): self.db.close(); self.engine.dispose()
        def device(self,uid):
            self.db.add(CallDevice(installation=f'd{uid}',user_id=uid,login=f'login{uid}',token_digest=f'digest{uid}',token='fixture',expires=self.now+timedelta(hours=1))); self.db.commit()
        def start(self,uid=2,target=1,key=None): return cb.start(self.db,uid,f'login{uid}',1,target,key or uuid4())
        def denied(self, status, uid=2,target=1, key=None):
            with self.assertRaises(cb.CallbackError) as cm: self.start(uid,target,key)
            self.assertEqual(cm.exception.status,status); self.db.rollback()
        def test_reverse_and_invitation(self):
            self.device(1); call=self.start(); self.assertNotEqual(call.id,1); self.assertEqual(call.victim_user_id,2); self.assertEqual(call.callback_target_id,1)
            self.assertEqual(call.status,'RINGING'); self.assertEqual(self.db.query(CallWork).filter_by(session_id=call.id,event='INVITATION',user_id=1).count(),1)
            self.assertTrue(callback_allowed(self.db,call)); accepted=orchestration.accept_call(self.db,call.id,1,'login1'); self.assertEqual(accepted.status,'CONNECTING')
        def test_forward_and_history(self):
            call=self.start(1,2); self.assertEqual(call.status,'ALL_CONTACTS_UNREACHABLE'); self.assertEqual(h.detail(self.db,2,call.id,eligible)['outcome'],'MISSED'); self.assertEqual(h.detail(self.db,1,call.id,eligible)['peer_name'],'U2'); self.assertEqual(h.detail(self.db,1,call.id,eligible)['call_kind'],'CALLBACK')
        def test_reverse_history_owner(self):
            call=self.start(); self.assertEqual(h.accident_summary(self.db,1,call.id,eligible)['accident_id'],1); self.assertEqual(h.accident_summary(self.db,2,call.id,eligible)['accident_id'],1); self.assertIsNone(h.accident_summary(self.db,3,call.id,eligible))
            self.db.query(EmergencyContact).update({'status':'REVOKED'}); self.db.commit(); self.assertIsNone(h.accident_summary(self.db,2,call.id,eligible)); self.assertIsNone(h.detail(self.db,2,call.id,eligible)['accident_id'])
        def test_targets(self):
            self.assertEqual(cb.targets(self.db,1,1),[{'user_id':2,'name':'U2'}]); self.assertEqual(cb.targets(self.db,2,1),[{'user_id':1,'name':'U1'}]); self.assertEqual(cb.targets(self.db,4,1),[])
            self.denied(404,4,1); self.denied(403,2,3); self.denied(403,1,3)
        def test_revocation(self):
            self.db.query(EmergencyContact).update({'status':'REVOKED'}); self.db.commit(); self.denied(403)
        def test_revoked_login(self):
            self.db.add(RevokedLogin(login='login2',expires=self.now+timedelta(hours=1))); self.db.commit(); self.denied(403)
        def test_idempotency_and_rate(self):
            key=uuid4(); a=self.start(key=key); b=self.start(key=key); self.assertEqual(a.id,b.id); self.assertEqual(self.db.query(Call).count(),2); self.denied(429)
        def test_active_conflict(self):
            self.device(1); self.start(); self.denied(409,1,2)
        def test_timeout_and_terminal(self):
            self.device(1); call=self.start(); call.invitation_started_at=self.now-timedelta(seconds=40); self.db.flush(); self.assertTrue(expire(self.db,call)); self.db.commit(); self.assertEqual(h.detail(self.db,1,call.id,eligible)['outcome'],'MISSED')
        def test_cancel_all(self):
            self.device(1); call=self.start(); root=orchestration.cancel_call_session(self.db,1); self.db.commit(); self.assertEqual(root.id,1); self.assertEqual(call.status,'CANCELLED')
        def test_consent_closes_reverse(self):
            self.device(1); call=self.start(); remove_consent(self.db,1,2); self.db.commit(); self.assertEqual(call.status,'ENDED')
        def test_root_uniqueness(self):
            self.start(); self.db.add(Call(accident_id=1,victim_user_id=1,livekit_room_name='dup',status='EXPIRED'));
            with self.assertRaises(IntegrityError): self.db.flush()
            self.db.rollback(); self.assertEqual(self.db.query(Call).count(),2)
        def test_accident_replay_not_callback(self):
            self.start(); root=orchestration.stage(self.db,self.db.get(Accident,1),'login1'); self.assertEqual(root.id,1)
        def test_cancelled_incident_denied(self):
            self.db.get(Accident,1).status='cancelled'; self.db.commit(); self.denied(409)
        def test_active_state_not_history(self):
            self.device(1); call=self.start(); self.assertEqual(cb.targets(self.db,2,call.id),[])
    return unittest.defaultTestLoader.loadTestsFromTestCase(Tests)

if __name__=='__main__': sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite()).wasSuccessful())
