"""Bounded emergency-only voice retries. SQL state is authoritative; no provider I/O.
Caller must have obtained audio credentials and recently polled the previous call.
No automatic retry of a callback. Retry delays are minimums, not delivery guarantees.
"""
import os
from datetime import datetime, timedelta
from uuid import uuid4
from sqlalchemy import or_
from app.models import Accident, User, Vehicle, EmergencyContact
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallDevice, RevokedLogin
from app.services.call_orchestration_service import ACTIVE, queue, close

SLOTS = ('emergency:1', 'emergency:2', 'emergency:3')
DELAYS = (10, 20)
MAX_LATE = 40
MAX_AGE = 360
CALLER_FRESH = 45


def enabled():
    return os.getenv('EMERGENCY_RETRY_ENABLED', 'false').strip().lower() == 'true'


def attempt_number(call):
    return SLOTS.index(call.workflow_slot) + 1 if call.workflow_slot in SLOTS else None


def retryable(call):
    return call.status in ('EXPIRED', 'ALL_CONTACTS_UNREACHABLE') or (
        call.status == 'FAILED' and call.failure_reason == 'Audio connection timeout')


def due_after(call):
    n = attempt_number(call)
    if n not in (1, 2) or not call.ended_at or not retryable(call):
        return None
    return call.ended_at + timedelta(seconds=DELAYS[n-1])


def record_activity(call, uid, login, *, issued=False, now=None):
    # Initial proof comes from successful token issuance, not push receipt.
    if (enabled() and call.workflow_slot in SLOTS and call.status in ACTIVE and
        call.victim_user_id == uid and login and call.victim_login == login and
        (issued or call.retry_seen_at is not None)):
        now = now or datetime.utcnow()
        if issued or call.retry_seen_at is None or now - call.retry_seen_at >= timedelta(seconds=5):
            call.retry_seen_at = now
            return True
    return False


def stop_workflow(db, call, uid, now=None):
    # Caller must already be authenticated by the router. Incident lock is held.
    if call.workflow_slot not in SLOTS or call.victim_user_id != uid:
        return
    now = now or datetime.utcnow()
    for row in db.query(Call).filter(Call.accident_id == call.accident_id,
                                    Call.workflow_slot.in_(SLOTS)).order_by(Call.id).populate_existing().with_for_update():
        row.retry_stopped_at = row.retry_stopped_at or now
        if row.status in ACTIVE:
            close(db, row, 'ENDED', 'Ended by participant')


def stage(db, accident_id, now=None):
    """One transaction per incident; lock incident, then caller/contact rows, then sessions.
    Unique (accident_id, workflow_slot) is the final duplicate-attempt guard.
    Caller commits or rolls back. Only previously invited, currently eligible contacts.
    """
    if not enabled(): return None
    now = now or datetime.utcnow()
    incident = db.query(Accident).filter_by(id=accident_id).populate_existing().with_for_update().first()
    if (incident is None or incident.status not in ('pending','emergency_sent') or not incident.timestamp
        or not timedelta(0) <= now - incident.timestamp <= timedelta(seconds=MAX_AGE)):
        return None
    vehicle = db.query(Vehicle).filter_by(id=incident.vehicle_id).populate_existing().with_for_update().first()
    if vehicle is None: return None
    uid = vehicle.user_id
    caller = db.query(User).filter_by(id=uid).populate_existing().with_for_update().first()
    if not caller or not caller.is_active: return None
    pairs = db.query(EmergencyContact).filter_by(user_id=uid).order_by(EmergencyContact.id).populate_existing().with_for_update().all()
    calls = db.query(Call).filter_by(accident_id=accident_id).order_by(Call.id).populate_existing().with_for_update().all()
    previous = sorted((c for c in calls if c.workflow_slot in SLOTS), key=attempt_number)
    if not previous or [c.workflow_slot for c in previous] != list(SLOTS[:len(previous)]): return None
    last = previous[-1]; due = due_after(last)
    if (due is None or not due <= now <= due + timedelta(seconds=MAX_LATE) or
        any(c.victim_user_id != uid or c.connected_at is not None or c.retry_stopped_at is not None or not retryable(c) for c in previous)):
        return None
    login = last.victim_login
    if (not login or db.get(RevokedLogin, login) is not None or last.retry_seen_at is None or
        not timedelta(0) <= now - last.retry_seen_at <= timedelta(seconds=CALLER_FRESH)):
        return None
    if not db.query(CallDevice.installation).filter_by(user_id=uid, login=login).filter(CallDevice.expires > now).first():
        return None
    if db.query(Call.id).join(Member).filter(Member.user_id == uid, Call.status.in_(ACTIVE),
        Member.status.in_(('PENDING','RINGING','ACCEPTED','CONNECTED'))).with_for_update().first(): return None
    ids = [c.id for c in previous]
    roster = db.query(Member).filter(Member.session_id.in_(ids), Member.participant_role == 'responder').populate_existing().with_for_update().all()
    original = {p.user_id for p in roster if p.session_id == previous[0].id}
    declined = {p.user_id for p in roster if p.status == 'REJECTED'}
    phones = {p.contact_user_id:p.phone_number for p in pairs if p.status == 'ACCEPTED' and p.paired_at is not None}
    peers = original.intersection(phones).difference(declined, {uid})
    eligible = {u.id for u in db.query(User).filter(User.id.in_(peers), User.is_active.is_(True)) if phones[u.id] == u.phone_number}
    busy = {x for x, in db.query(Member.user_id).join(Call).filter(Member.user_id.in_(eligible), Call.status.in_(ACTIVE),
        Member.status.in_(('PENDING','RINGING','ACCEPTED','CONNECTED')))}
    eligible -= busy
    reachable = {x for x, in db.query(CallDevice.user_id).filter(CallDevice.user_id.in_(eligible), CallDevice.expires > now)}
    if not reachable: return None  # reconsider until bounded grace expires; no empty ringing attempt
    call = Call(accident_id=accident_id, workflow_slot=SLOTS[len(previous)], victim_user_id=uid,
                victim_login=login, livekit_room_name='emergency_'+uuid4().hex, status='RINGING', invitation_started_at=now, revision=1)
    db.add(call); db.flush()
    db.add(Member(session_id=call.id,user_id=uid,participant_role='victim',status='PENDING'))
    db.add_all(Member(session_id=call.id,user_id=x,participant_role='responder',status='RINGING' if x in reachable else 'MISSED',
                       failure_reason=None if x in reachable else 'No registered device') for x in sorted(eligible))
    db.flush(); queue(db,call,'INVITATION',reachable); queue(db,call,'RETRY_READY',[uid])
    return call


def tick(factory):
    if not enabled(): return 0
    now = datetime.utcnow()
    with factory() as db:
        candidates = [x for x, in db.query(Call.accident_id).filter(Call.workflow_slot.in_(SLOTS[:2]),
            Call.ended_at >= now-timedelta(seconds=MAX_LATE+max(DELAYS)), Call.ended_at <= now-timedelta(seconds=min(DELAYS)),
            Call.retry_seen_at.isnot(None), Call.retry_stopped_at.is_(None), Call.connected_at.is_(None),
            Call.status.in_(('EXPIRED','ALL_CONTACTS_UNREACHABLE','FAILED'))).distinct().order_by(Call.accident_id).limit(40)]
    count = 0
    for aid in candidates:
        with factory() as db:
            call = stage(db,aid,now)
            if call is not None: count += 1
            db.commit()
    return count
