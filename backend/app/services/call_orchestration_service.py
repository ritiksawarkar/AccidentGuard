"""Lock the session first for all decisions. No network activity in a transaction."""
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import or_
from app.models import Accident, User, EmergencyContact, Notification
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallWork, CallDevice

INVITATION_TIMEOUT_SECONDS = 35
ACTIVE = ("RINGING", "CONNECTING", "CONNECTED")
CLOSED = ("ENDED", "CANCELLED", "EXPIRED", "FAILED", "ALL_CONTACTS_UNREACHABLE")


def lock(db, sid):
    return db.query(Call).filter_by(id=sid).populate_existing().with_for_update().first()


def members(db, call):
    return db.query(Member).filter_by(session_id=call.id).order_by(Member.user_id).populate_existing().with_for_update().all()


def deadline(call):
    return (call.invitation_started_at or call.created_at or datetime.min) + timedelta(seconds=35)


def eligible(db, owner, target):
    return db.query(EmergencyContact.id).join(User, User.id == EmergencyContact.contact_user_id).filter(
        EmergencyContact.user_id == owner, EmergencyContact.contact_user_id == target,
        EmergencyContact.paired_at.isnot(None), EmergencyContact.status == "ACCEPTED",
        EmergencyContact.phone_number == User.phone_number, User.is_active.is_(True),
        User.id != owner).first() is not None


def callback_allowed(db, call):
    if call.callback_target_id is None:
        return True
    if not call.accident or call.accident.status == "cancelled" or not call.accident.vehicle:
        return False
    owner = call.accident.vehicle.user_id
    caller, target = call.victim_user_id, call.callback_target_id
    active = db.query(User.id).filter(User.id.in_([caller, target]), User.is_active.is_(True)).count()
    return active == 2 and ((owner == caller and eligible(db, owner, target)) or
                            (owner == target and eligible(db, owner, caller)))


def call_consent(db, call, target):
    if call.callback_target_id is not None:
        return target == call.callback_target_id and callback_allowed(db, call)
    return eligible(db, call.victim_user_id, target)


def queue(db, call, event, targets, alert=False):
    """Fan out per authenticated installation. No credentials or coordinates in work rows."""
    now = datetime.utcnow()
    targets = set(targets)
    if not targets:
        return
    devices = db.query(CallDevice).filter(CallDevice.user_id.in_(targets), CallDevice.expires > now).all()
    notices = {}
    if alert:
        for user in db.query(User).filter(User.id.in_(targets)):
            row = Notification(accident_id=call.accident_id, recipient_phone=user.phone_number,
                               message_body=event, status="queued" if any(d.user_id == user.id for d in devices)
                               else "unavailable")
            db.add(row)
            notices[user.id] = row
        db.flush()
    for device in devices:
        db.add(CallWork(session_id=call.id, event=event, user_id=device.user_id,
                        installation=device.installation, login=device.login, revision=call.revision,
                        notification_id=notices[device.user_id].id if alert else None,
                        dedup=f"{call.id}:{call.revision}:{event}:{device.installation}", due=now,
                        expires=deadline(call) if event in ("INVITATION", "RETRY_READY") else now + timedelta(minutes=5)))


def close(db, call, status, reason):
    if call.status in CLOSED:
        # Repeated closes can rescue exhausted cleanup without changing the
        # original decision. Never requeue invitations, completed or expired work.
        now = datetime.utcnow()
        tasks = db.query(CallWork).filter(CallWork.session_id == call.id,
            CallWork.state == "failed", CallWork.expires > now, CallWork.due <= now,
            CallWork.event.in_((*CLOSED, "ACCIDENT_CANCELLED", "CLOSE_ROOM"))).with_for_update()
        for task in tasks:
            if task.attempts < (12 if task.event == "CLOSE_ROOM" else 7):
                task.state, task.due, task.completed_at = "queued", now, None
        return False
    call.status = status
    call.ended_at = now = datetime.utcnow()
    call.revision += 1
    if status == "CANCELLED":
        call.cancellation_reason = reason
    else:
        call.failure_reason = reason
    db.flush()
    participants = members(db, call)
    for p in participants:
        if p.status == "RINGING":
            p.status = "MISSED"
        elif p.status in ("PENDING", "ACCEPTED", "CONNECTED"):
            p.status = "DISCONNECTED"
            p.left_at = p.left_at or now
    queue(db, call, status, [p.user_id for p in participants])
    if status != "ALL_CONTACTS_UNREACHABLE" or any(p.participant_role == "responder" for p in participants):
        db.add(CallWork(session_id=call.id, event="CLOSE_ROOM", revision=call.revision,
                        due=now, expires=now + timedelta(hours=1), dedup=f"close:{call.id}"))
    return True


def expire(db, call):
    now = datetime.utcnow()
    if call.status == "RINGING" and now >= deadline(call):
        return close(db, call, "EXPIRED", "Invitation expired")
    if call.status in ("CONNECTING", "CONNECTED"):
        if now >= (call.accepted_at or call.created_at) + timedelta(hours=2):
            return close(db, call, "ENDED", "Duration limit")
        if call.status == "CONNECTING" and now >= (call.accepted_at or call.created_at) + timedelta(seconds=90):
            return close(db, call, "FAILED", "Audio connection timeout")
    return False


def remove_consent(db, owner, target):
    if target is None:
        return
    rows = db.query(Call).join(Member).filter(
        or_((Call.victim_user_id == owner) & (Member.user_id == target),
            (Call.callback_target_id == owner) & (Call.victim_user_id == target) & (Member.user_id == owner)),
        Call.status.in_(ACTIVE)).order_by(Call.id).populate_existing().with_for_update().all()
    for call in rows:
        if call.callback_target_id is not None or call.winning_contact_user_id == target:
            close(db, call, "ENDED", "Contact consent withdrawn")
        elif call.status == "RINGING":
            decline(db, call, target, "Consent withdrawn")


def decline(db, call, uid, reason, status="REJECTED"):
    participants = members(db, call)
    p = next((m for m in participants if m.user_id == uid and m.participant_role == "responder"), None)
    if not p:
        return "FORBIDDEN"
    if p.status == "REJECTED":
        return "OK"
    if call.status != "RINGING" or p.status != "RINGING" or expire(db, call):
        return "CONFLICT"
    p.status, p.rejection_reason = status, reason
    db.flush()
    if not any(m.status == "RINGING" for m in participants):
        rejected = any(m.status == "REJECTED" for m in participants)
        close(db, call, "FAILED" if rejected else "ALL_CONTACTS_UNREACHABLE",
              "All invitations declined" if rejected else "No reachable contacts")
    else:
        queue(db, call, status, [uid])
    return "OK"


class CallOrchestrationService:
    @staticmethod
    def stage(db, accident, login):
        # The caller owns the incident lock. Never manufacture a new call for old history.
        existing = db.query(Call).filter_by(accident_id=accident.id, workflow_slot="emergency:1").with_for_update().first()
        if existing:
            expire(db, existing)
            return existing
        now = datetime.utcnow()
        if (accident.status not in ("pending", "emergency_sent") or not accident.timestamp
                or now - accident.timestamp >= timedelta(seconds=INVITATION_TIMEOUT_SECONDS)):
            return None
        victim = accident.vehicle.user_id
        # Lock candidate contact rows before publishing any ringing state.
        contacts = db.query(EmergencyContact).filter(EmergencyContact.user_id == victim,
            EmergencyContact.status == "ACCEPTED", EmergencyContact.paired_at.isnot(None)
        ).with_for_update().all()
        phones = {c.contact_user_id: c.phone_number for c in contacts}
        recipients = [u.id for u in db.query(User).filter(User.id.in_(phones.keys()), User.id != victim,
                      User.is_active.is_(True)) if phones[u.id] == u.phone_number]
        reachable = {uid for uid, in db.query(CallDevice.user_id).filter(
            CallDevice.user_id.in_(recipients), CallDevice.expires > now)}
        call = Call(accident_id=accident.id, victim_user_id=victim, victim_login=login,
                    livekit_room_name="emergency_" + uuid4().hex, status="RINGING",
                    invitation_started_at=accident.timestamp, revision=1)
        db.add(call)
        db.flush()
        db.add(Member(session_id=call.id, user_id=victim, participant_role="victim", status="PENDING"))
        db.add_all(Member(session_id=call.id, user_id=uid, participant_role="responder",
                          status="RINGING" if uid in reachable else "MISSED",
                          failure_reason=None if uid in reachable else "No registered device")
                   for uid in recipients)
        db.flush()
        queue(db, call, "INVITATION", reachable)
        queue(db, call, "ACCIDENT", [victim, *recipients], alert=True)
        if not reachable:
            close(db, call, "ALL_CONTACTS_UNREACHABLE", "No eligible registered devices")
        return call

    @staticmethod
    def initiate_emergency_call(db, accident_id):
        incident = db.query(Accident).filter_by(id=accident_id).populate_existing().with_for_update().first()
        if incident is None:
            return None
        call = CallOrchestrationService.stage(db, incident, None)
        db.commit()
        return call

    @staticmethod
    def accept_call(db, session_id, user_id, login=None):
        # Fast losing path. A fresh locking read decides every potentially successful request.
        snapshot = db.query(Call.winning_contact_user_id).filter_by(id=session_id).first()
        if not snapshot:
            return None
        if snapshot[0] not in (None, user_id):
            raise ValueError("Another responder was selected")
        db.rollback()
        call = lock(db, session_id)
        if not call:
            return None
        if expire(db, call) or call.status not in ACTIVE:
            db.commit()
            raise ValueError("Invitation closed")
        if not callback_allowed(db, call):
            raise ValueError("Consent unavailable")
        if call.winning_contact_user_id is not None:
            if call.winning_contact_user_id != user_id or call.winner_login != login:
                raise ValueError("Another responder or device was selected")
            db.commit()
            return call
        participants = members(db, call)
        winner = next((p for p in participants if p.user_id == user_id and p.status == "RINGING"
                       and p.participant_role == "responder"), None)
        if not winner or call.status != "RINGING" or not call_consent(db, call, user_id):
            raise ValueError("Invitation unavailable")
        call.winning_contact_user_id, call.winner_login = user_id, login
        call.status = "CONNECTING"
        call.revision += 1
        call.accepted_at = winner.accepted_at = datetime.utcnow()
        winner.status = "ACCEPTED"
        others = [p for p in participants if p.status == "RINGING"]
        for p in others:
            p.status = "ALREADY_CONNECTED"
        queue(db, call, "ACCEPTED", [call.victim_user_id, user_id])
        queue(db, call, "TAKEN", [p.user_id for p in others])
        db.commit()
        return call

    @staticmethod
    def reject_call(db, session_id, user_id, reason):
        call = lock(db, session_id)
        result = decline(db, call, user_id, reason) if call else "NOT_FOUND"
        db.commit()
        return result

    @staticmethod
    def cancel_call_session(db, accident_id, reason="Accident cancelled"):
        calls = db.query(Call).filter_by(accident_id=accident_id).order_by(Call.id).populate_existing().with_for_update().all()
        for call in calls:
            close(db, call, "CANCELLED", reason)
        return next((call for call in calls if call.workflow_slot == "emergency:1"), None)
