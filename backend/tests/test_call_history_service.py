"""Run standalone against real ORM models using an in-memory DB; no production imports of app.database."""
import sys
import types
import unittest
from datetime import datetime, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# Keep this file's isolated bootstrap out of normal pytest imports. Execute directly.

def suite():
    fake = types.ModuleType("app.database")
    fake.Base = declarative_base()
    sys.modules["app.database"] = fake
    from app.models import User, Vehicle, Accident, EmergencyContact
    from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallHistoryRead
    from app.services import call_history_service as h
    from app.services.call_history_search import search, enrich_detail
    from app.schemas.call import HistorySearch
    from unittest.mock import patch
    now = datetime(2026, 1, 1, 12)

    class Tests(unittest.TestCase):
        def setUp(self):
            self.engine = create_engine("sqlite:///:memory:")
            fake.Base.metadata.create_all(self.engine)
            self.db = sessionmaker(bind=self.engine)()
            self.db.add_all(User(id=i, full_name=f"User {i}", email=f"u{i}@example.invalid", phone_number=str(i), password_hash="fixture") for i in range(1, 5))
            self.db.add(Vehicle(id=1, user_id=1, name="test", vehicle_number="TEST"))
            self.db.commit()
        def tearDown(self):
            self.db.close(); self.engine.dispose()
        def call(self, sid, state="EXPIRED", responder="MISSED", connected=False):
            self.db.add(Accident(id=sid, vehicle_id=1, date_str="2026-01-01", time_str="12:00"))
            self.db.flush()
            self.db.add(Call(id=sid, accident_id=sid, victim_user_id=1, livekit_room_name=f"fixture-{sid}", status=state,
                winning_contact_user_id=2 if connected else None, created_at=now,
                connected_at=now if connected else None, last_media_at=now+timedelta(seconds=12) if connected else None, ended_at=now+timedelta(seconds=20)))
            self.db.flush()
            self.db.add_all([Member(session_id=sid,user_id=1,participant_role="victim",status="DISCONNECTED"), Member(session_id=sid,user_id=2,participant_role="responder",status=responder), Member(session_id=sid,user_id=3,participant_role="responder",status="ALREADY_CONNECTED")])
            self.db.commit()
        def consent(self, db, owner, target): return target == 2
        def test_incoming_outgoing_and_isolation(self):
            self.call(1)
            self.assertEqual(h.page(self.db,1,self.consent)[0]["direction"],"OUTGOING")
            self.assertEqual(h.page(self.db,2,self.consent)[0]["outcome"],"MISSED")
            self.assertEqual(h.page(self.db,4,self.consent),[])
            self.assertIsNone(h.detail(self.db,4,1,self.consent))
            self.assertFalse(h.mark_read(self.db,4,1))
        def test_read_idempotent(self):
            self.call(1)
            self.assertEqual(h.unread_count(self.db,2),1)
            self.assertTrue(h.mark_read(self.db,2,1)); self.assertTrue(h.mark_read(self.db,2,1))
            self.assertEqual(h.unread_count(self.db,2),0)
            self.assertEqual(self.db.query(CallHistoryRead).count(),1)
            self.assertFalse(h.detail(self.db,2,1,self.consent)["unread"])
        def test_count_and_filter_precedence(self):
            self.call(1,"CANCELLED"); self.call(2,"EXPIRED","REJECTED"); self.call(3,"EXPIRED"); self.call(4,"FAILED","MISSED")
            self.assertEqual(h.unread_count(self.db,2),2)
            self.assertEqual([r["id"] for r in h.page(self.db,2,self.consent,missed_only=True)],[4,3])
            self.assertEqual(h.unread_count(self.db,1),0); self.assertEqual(h.unread_count(self.db,3),0)
        def test_active_excluded(self):
            self.call(1,"RINGING","RINGING")
            self.assertEqual(h.page(self.db,2,self.consent),[])
            self.assertFalse(h.mark_read(self.db,2,1))
        def test_pagination(self):
            for i in range(1,53): self.call(i)
            first=h.page(self.db,2,self.consent); self.assertEqual(len(first),50)
            self.assertEqual([r["id"] for r in h.page(self.db,2,self.consent,first[-1]["id"])],[2,1])
        def test_consent_and_span(self):
            self.call(1,"ENDED","DISCONNECTED",True)
            self.assertEqual(h.detail(self.db,2,1,self.consent)["observed_span_seconds"],12)
            self.assertEqual(h.detail(self.db,2,1,self.consent)["accident_id"],1)
            self.assertIsNone(h.detail(self.db,2,1,lambda *_:False)["accident_id"])
            self.assertIsNone(h.detail(self.db,3,1,self.consent)["observed_span_seconds"])
        def test_unknown_duration(self):
            self.call(1,"FAILED","DISCONNECTED")
            self.assertIsNone(h.detail(self.db,2,1,self.consent)["observed_span_seconds"])
        def test_read_isolation(self):
            self.call(1)
            member=self.db.query(Member).filter_by(session_id=1,user_id=3).one(); member.status="MISSED"; self.db.commit()
            self.assertTrue(h.mark_read(self.db,2,1)); self.assertEqual(h.unread_count(self.db,3),1)
        def test_accident_summary_owner(self):
            from app.services.call_orchestration_service import eligible
            self.call(1)
            result = h.accident_summary(self.db,1,1,eligible)
            self.assertEqual(result["accident_id"],1)
            self.assertEqual(set(result), {"accident_id","status","occurred_at_ms","location_source","impact_g"})
        def test_accident_summary_consent_revocation(self):
            from app.services.call_orchestration_service import eligible
            self.call(1)
            self.assertIsNone(h.accident_summary(self.db,2,1,eligible))
            contact=EmergencyContact(user_id=1,contact_user_id=2,name="test",phone_number="2",status="ACCEPTED",paired_at=now)
            self.db.add(contact); self.db.commit()
            self.assertEqual(h.accident_summary(self.db,2,1,eligible)["accident_id"],1)
            self.assertIsNone(h.accident_summary(self.db,4,1,eligible))
            contact.status="REVOKED"; self.db.commit()
            self.assertIsNone(h.accident_summary(self.db,2,1,eligible))
        def test_accident_summary_owner_mismatch(self):
            from app.services.call_orchestration_service import eligible
            self.call(1)
            self.db.get(Vehicle,1).user_id=4; self.db.commit()
            self.assertIsNone(h.accident_summary(self.db,1,1,eligible))
        def test_accident_summary_active_or_missing(self):
            from app.services.call_orchestration_service import eligible
            self.call(1,"RINGING","RINGING")
            self.assertIsNone(h.accident_summary(self.db,1,1,eligible))
            self.assertIsNone(h.accident_summary(self.db,1,999,eligible))
        def test_accident_summary_changed_phone(self):
            from app.services.call_orchestration_service import eligible
            self.call(1)
            self.db.add(EmergencyContact(user_id=1,contact_user_id=2,name="test",phone_number="wrong",status="ACCEPTED",paired_at=now)); self.db.commit()
            self.assertIsNone(h.accident_summary(self.db,2,1,eligible))
        def find(self, uid, **criteria):
            return search(self.db, uid, HistorySearch(**criteria))

        def test_reference_group_and_recipient_privacy(self):
            self.call(1, "ENDED", "DISCONNECTED", True)
            group = self.find(1)[0]
            self.assertTrue(group["is_group"])
            self.assertFalse(group["can_call"])
            self.assertEqual(group["peer_name"], "Emergency contacts")
            receiver = self.find(2)[0]
            self.assertFalse(receiver["is_group"])
            self.assertEqual(receiver["peer_name"], "User 1")
            self.assertEqual(receiver["observed_span_seconds"], 12)
            self.assertEqual(self.find(2, text="User 3"), [])
            self.assertEqual(self.find(4), [])
            self.assertNotIn("phone", str(receiver))

        def test_group_member_search_respects_pairing_and_owner(self):
            self.call(1)
            self.db.get(User, 3).phone_number = "+12025550121"
            pair = EmergencyContact(user_id=1, contact_user_id=3, name="Paired alias",
                                    phone_number="+12025550121", status="ACCEPTED", paired_at=now)
            self.db.add(pair)
            self.db.commit()
            for text in ("alias", "555-0121"):
                self.assertTrue(self.find(1, text=text)[0]["is_group"])
                self.assertEqual(self.find(2, text=text), [])
            pair.status = "REVOKED"
            self.db.commit()
            self.assertEqual(self.find(1, text="alias"), [])
            self.assertEqual(self.find(1, text="555-0121"), [])
        def test_search_before_paging_and_direction(self):
            for i in range(1, 54):
                self.call(i, "FAILED" if i == 1 else "EXPIRED", "REJECTED" if i == 1 else "MISSED")
            self.assertEqual([r["id"] for r in self.find(2, text="dEcLin", direction="INCOMING")], [1])
            self.assertEqual(self.find(1, direction="MISSED"), [])
            self.assertEqual(self.find(2, direction="OUTGOING"), [])
            self.assertEqual(self.find(2, text="%"), [])
            self.assertEqual(len(self.find(1, text="not ans", status="UNANSWERED")), 50)
            page = self.find(2, text="usEr 1", direction="MISSED")
            self.assertEqual(len(page), 50)
            self.assertEqual([r["id"] for r in self.find(2, before_id=page[-1]["id"], status="MISSED")], [3,2])
            self.assertEqual(self.find(2, before_id=999), [])

        def test_search_time_bounds_and_participant_status(self):
            self.call(1)
            ms = h.millis(now)
            self.assertEqual(len(self.find(3, start_ms=ms, end_ms=ms+1, status="ANSWERED_ELSEWHERE")), 1)
            self.assertEqual(self.find(3, end_ms=ms), [])
            self.assertEqual(self.find(2, start_ms=ms+1), [])
            self.assertEqual(len(self.find(2, kind="EMERGENCY", text="incoming")), 1)
            self.assertEqual(self.find(2, kind="CALLBACK"), [])

        def test_individual_contact_requires_own_current_pair(self):
            self.call(1)
            self.db.query(Member).filter_by(user_id=3).delete()
            self.db.get(User,2).phone_number="+12025550102"
            pair=EmergencyContact(user_id=1,contact_user_id=2,name="Trusted alias",phone_number="+12025550102",status="ACCEPTED",paired_at=now)
            self.db.add(pair)
            self.db.commit()
            from app.services.call_orchestration_service import eligible
            def detail(uid):
                return enrich_detail(self.db,uid,h.detail(self.db,uid,1,eligible))
            with patch("app.services.call_callback_service.enabled",return_value=False):
                self.assertEqual(self.find(1, text="555-01")[0]["peer_name"],"Trusted alias")
                self.assertTrue(self.find(1, text="alias")[0]["can_call"])
                self.assertEqual(detail(1)["participants"][0]["phone"],pair.phone_number)
                self.assertEqual(detail(1)["callback_targets"],[])
                self.assertFalse(self.find(2)[0]["can_call"])
                self.assertNotIn("phone",detail(2)["participants"][0])
            with patch("app.services.call_callback_service.enabled",return_value=True):
                self.assertTrue(self.find(2)[0]["can_call"])
                self.assertEqual(detail(2)["callback_targets"][0]["user_id"],1)
                pair.status="REVOKED"
                self.db.commit()
                self.assertEqual(detail(1)["participants"],[])
                self.assertFalse(self.find(1)[0]["can_call"])
                self.assertEqual(self.find(1,text="555"),[])

        def test_timeline_is_scoped_and_excludes_callbacks(self):
            self.call(1)
            self.call(2)
            for sid,slot in [(3,"emergency:2"),(4,"callback:fixture")]:
                self.db.add(Call(id=sid,accident_id=1,workflow_slot=slot,callback_target_id=2 if sid==4 else None,
                    victim_user_id=1,livekit_room_name=f"room-{sid}",status="EXPIRED",created_at=now))
                self.db.flush()
                for uid in (1,2):
                    self.db.add(Member(session_id=sid,user_id=uid,participant_role="victim" if uid==1 else "responder",status="MISSED"))
            self.db.commit()
            self.assertEqual([r["id"] for r in self.find(2,kind="RETRY")],[3])
            self.assertEqual([r["id"] for r in self.find(2,kind="CALLBACK")],[4])
            for uid, sid, expected in [(1,1,[1,3]),(2,3,[1,3]),(3,1,[1]),(2,4,[])]:
                self.assertEqual([x["id"] for x in enrich_detail(self.db,uid,h.detail(self.db,uid,sid,self.consent))["attempts"]],expected)

    return unittest.defaultTestLoader.loadTestsFromTestCase(Tests)

if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(suite())
    sys.exit(not result.wasSuccessful())
