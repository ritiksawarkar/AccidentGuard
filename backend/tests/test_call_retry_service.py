"""Isolated ORM tests; SQLite does not prove MySQL/TiDB row lock behavior."""
import sys,types,unittest,os
from datetime import datetime,timedelta
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base,sessionmaker

def suite():
    fake=types.ModuleType('app.database'); fake.Base=declarative_base(); sys.modules['app.database']=fake
    from app.models import User, Vehicle, Accident, EmergencyContact
    from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallDevice, CallWork, RevokedLogin
    from app.services import call_retry_service as retry, call_history_service as history
    from app.services.call_orchestration_service import eligible, close, CallOrchestrationService
    class Tests(unittest.TestCase):
        def setUp(self):
            self.flag=patch.dict(os.environ,{'EMERGENCY_RETRY_ENABLED':'true'}); self.flag.start(); self.addCleanup(self.flag.stop)
            self.engine=create_engine('sqlite:///:memory:'); fake.Base.metadata.create_all(self.engine)
            self.factory=sessionmaker(bind=self.engine); self.db=self.factory(); self.now=datetime.utcnow()
            self.db.add_all(User(id=i,full_name=f'U{i}',email=f'u{i}@example.invalid',phone_number=str(i),password_hash='fixture') for i in range(1,5))
            self.db.add(Vehicle(id=1,user_id=1,name='test',vehicle_number='TEST')); self.db.flush()
            self.db.add(Accident(id=1,vehicle_id=1,date_str='2026-01-01',time_str='12:00',timestamp=self.now-timedelta(seconds=60))); self.db.flush()
            self.db.add(Call(id=1,accident_id=1,victim_user_id=1,victim_login='l1',livekit_room_name='original',status='EXPIRED',ended_at=self.now-timedelta(seconds=11),retry_seen_at=self.now-timedelta(seconds=12))); self.db.flush()
            self.db.add_all([Member(session_id=1,user_id=1,participant_role='victim',status='DISCONNECTED'),Member(session_id=1,user_id=2,participant_role='responder',status='MISSED'),Member(session_id=1,user_id=3,participant_role='responder',status='MISSED')])
            self.db.add_all(EmergencyContact(user_id=1,contact_user_id=i,name='pair',phone_number=str(i),status='ACCEPTED',paired_at=self.now) for i in [2,3,4]); self.db.add_all(CallDevice(installation=f'd{i}',user_id=i,login=f'l{i}',token_digest=f'digest{i}',token='fixture',expires=self.now+timedelta(hours=1)) for i in [1,2,3,4]); self.db.commit()
        def tearDown(self): self.db.close(); self.engine.dispose()
        def root(self): return self.db.get(Call,1)
        def stage(self,now=None):
            c=retry.stage(self.db,1,now or self.now); self.db.commit(); return c
        def deny(self): self.db.commit(); self.assertIsNone(self.stage()); self.assertEqual(self.db.query(Call).count(),1)
        def test_second_and_dedup(self):
            c=self.stage(); self.assertEqual(c.workflow_slot,'emergency:2'); self.assertNotEqual(c.livekit_room_name,'original'); self.assertIsNone(self.stage()); self.assertEqual(self.db.query(Call).count(),2)
            self.assertEqual({p.user_id for p in c.participants},{1,2,3}); self.assertEqual(self.db.query(CallWork).filter_by(session_id=c.id,event='INVITATION').count(),2); self.assertEqual(self.db.query(CallWork).filter_by(session_id=c.id,event='RETRY_READY').count(),1)
        def test_third_max_and_history(self):
            c=self.stage(); c.status='EXPIRED'; c.ended_at=self.now+timedelta(seconds=35); c.retry_seen_at=self.now+timedelta(seconds=34); self.db.commit()
            self.assertIsNone(self.stage(self.now+timedelta(seconds=54))); third=self.stage(self.now+timedelta(seconds=55)); self.assertEqual(third.workflow_slot,'emergency:3'); third.status='EXPIRED'; third.ended_at=self.now+timedelta(seconds=90); third.retry_seen_at=self.now+timedelta(seconds=89); self.db.commit(); self.assertIsNone(self.stage(self.now+timedelta(seconds=111)))
            row=history.detail(self.db,2,third.id,eligible); self.assertEqual(row['attempt_number'],3); self.assertEqual(row['workflow_root_id'],1); self.assertIsNone(history.detail(self.db,4,third.id,eligible))
        def test_delay(self): self.root().ended_at=self.now-timedelta(seconds=9); self.deny()
        def test_late(self): self.root().ended_at=self.now-timedelta(seconds=70); self.deny()
        def test_connected(self): self.root().connected_at=self.now-timedelta(seconds=30); self.deny()
        def test_cancelled(self): self.db.get(Accident,1).status='cancelled'; self.deny()
        def test_resolved(self): self.db.get(Accident,1).status='patient_admitted'; self.deny()
        def test_no_activity(self): self.root().retry_seen_at=None; self.deny()
        def test_stale_activity(self): self.root().retry_seen_at=self.now-timedelta(seconds=46); self.deny()
        def test_revoked_login(self): self.db.add(RevokedLogin(login='l1',expires=self.now+timedelta(hours=1))); self.deny()
        def test_no_caller_device(self): self.db.query(CallDevice).filter_by(user_id=1).delete(); self.deny()
        def test_rejected_and_revoked(self):
            self.db.query(Member).filter_by(user_id=2).update({'status':'REJECTED'}); self.db.query(EmergencyContact).filter_by(contact_user_id=3).update({'status':'REVOKED'}); self.deny()
        def test_exclude_rejected(self):
            self.db.query(Member).filter_by(user_id=2).update({'status':'REJECTED'}); self.db.commit(); c=self.stage(); self.assertEqual({p.user_id for p in c.participants},{1,3})
        def test_stop_before_or_after_creation(self):
            c=self.stage(); retry.stop_workflow(self.db,self.root(),1,self.now); self.db.commit(); self.assertEqual(c.status,'ENDED'); self.assertIsNotNone(self.root().retry_stopped_at); self.assertIsNone(self.stage())
        def test_stop_before_creation(self): retry.stop_workflow(self.db,self.root(),1,self.now); self.deny()
        def test_all_declined(self): self.root().status='FAILED'; self.root().failure_reason='All invitations declined'; self.deny()
        def test_audio_failure(self): self.root().status='FAILED'; self.root().failure_reason='Audio connection timeout'; self.db.commit(); self.assertIsNotNone(self.stage())
        def test_feature_off(self):
            with patch.dict(os.environ,{'EMERGENCY_RETRY_ENABLED':'false'}): self.deny()
        def test_restart_scan(self):
            self.db.close(); self.assertEqual(retry.tick(self.factory),1); self.assertEqual(retry.tick(self.factory),0); self.db=self.factory(); self.assertEqual(self.db.query(Call).count(),2)
        def test_activity_requires_token_and_correct_login(self):
            c=self.root(); c.status='RINGING'; c.retry_seen_at=None
            self.assertFalse(retry.record_activity(c,1,'l1',now=self.now)); self.assertFalse(retry.record_activity(c,2,'l2',issued=True,now=self.now)); self.assertTrue(retry.record_activity(c,1,'l1',issued=True,now=self.now)); self.assertFalse(retry.record_activity(c,1,'bad',issued=True,now=self.now)); self.assertTrue(retry.record_activity(c,1,'l1',now=self.now+timedelta(seconds=6)))
        def test_other_active_call(self):
            self.db.add(Call(accident_id=1,workflow_slot='callback:fixture',victim_user_id=1,livekit_room_name='other',status='RINGING',callback_target_id=2)); self.db.flush(); c=self.db.query(Call).filter_by(livekit_room_name='other').one(); self.db.add(Member(session_id=c.id,user_id=1,participant_role='victim',status='PENDING')); self.db.commit(); self.assertIsNone(self.stage())
        def test_first_accept_wins(self):
            c=self.stage(); cid=c.id; result=CallOrchestrationService.accept_call(self.db,cid,2,'l2'); self.assertEqual(result.status,'CONNECTING'); self.assertEqual(result.winning_contact_user_id,2)
            with self.assertRaises(ValueError): CallOrchestrationService.accept_call(self.db,cid,3,'l3')
    return unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
if __name__=='__main__': sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite()).wasSuccessful())
