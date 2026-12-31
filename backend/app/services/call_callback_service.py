"""User-requested, participant-scoped callbacks. No automatic calls or provider I/O here."""
from datetime import datetime, timedelta
from uuid import UUID, uuid4
import os

from app.models import Accident, User, Vehicle, EmergencyContact
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallDevice, RevokedLogin
from app.services.call_orchestration_service import ACTIVE, CLOSED, eligible, queue, close


def enabled():
    return os.getenv("EMERGENCY_CALLBACK_ENABLED", "false").strip().lower() == "true"


class CallbackError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def incident_owner(db, accident_id):
    return (db.query(Vehicle.user_id).join(Accident, Accident.vehicle_id == Vehicle.id)
            .filter(Accident.id == accident_id).scalar())


def targets(db, uid, sid):
    source = db.query(Call).join(Member).filter(Call.id == sid, Member.user_id == uid,
                                                Call.status.in_(CLOSED)).first()
    if source is None:
        return []
    owner = incident_owner(db, source.accident_id)
    accident = db.get(Accident, source.accident_id)
    if owner is None or accident is None or accident.status == "cancelled":
        return []
    peers = (db.query(User).join(Member, Member.user_id == User.id)
             .filter(Member.session_id == sid, User.id != uid, User.is_active.is_(True)).all())
    return [dict(user_id=p.id, name=p.full_name) for p in peers
            if (uid == owner and eligible(db, owner, p.id)) or
               (p.id == owner and eligible(db, owner, uid))]


def start(db, uid, login, sid, target, request_id):
    """Caller and target user locks serialize callbacks across incidents. Incident lock
    serializes cancellation and same-incident emergency creation. Caller login is rechecked.
    Existing accident creation keeps its original priority and transaction semantics.
    """
    if not login or uid == target:
        raise CallbackError(403, "Callback unavailable")
    try:
        key = f"callback:{uid}:{UUID(str(request_id))}"
    except (ValueError, TypeError, AttributeError):
        raise CallbackError(422, "Invalid request identifier") from None
    snapshot = db.query(Call.accident_id).join(Member).filter(Call.id == sid, Member.user_id == uid).first()
    if snapshot is None:
        raise CallbackError(404, "History not found")
    accident_id = snapshot[0]
    db.rollback()  # release snapshot before fresh locking reads
    accident = db.query(Accident).filter_by(id=accident_id).populate_existing().with_for_update().first()
    if accident is None or accident.status == "cancelled":
        raise CallbackError(409, "Emergency unavailable")
    users = db.query(User).filter(User.id.in_([uid, target])).order_by(User.id).populate_existing().with_for_update().all()
    if len(users) != 2 or any(not u.is_active for u in users) or db.get(RevokedLogin, login) is not None:
        raise CallbackError(403, "Callback unavailable")
    # Lock the consent row before the source call, consistent with contact revocation.
    vehicle = db.query(Vehicle).filter_by(id=accident.vehicle_id).populate_existing().with_for_update().first()
    owner = vehicle.user_id if vehicle else None
    peer = target if uid == owner else uid
    if owner not in (uid, target):
        raise CallbackError(403, "Callback not authorized")
    phone = next(u.phone_number for u in users if u.id == peer)
    pairs = db.query(EmergencyContact).filter_by(user_id=owner, contact_user_id=peer).populate_existing().with_for_update().all()
    if not any(p.status == "ACCEPTED" and p.paired_at is not None and p.phone_number == phone for p in pairs):
        raise CallbackError(403, "Callback not authorized")
    source = db.query(Call).filter_by(id=sid).populate_existing().with_for_update().first()
    participants = db.query(Member).filter(Member.session_id == sid, Member.user_id.in_([uid, target])).populate_existing().with_for_update().all()
    if source is None or source.accident_id != accident_id or source.status not in CLOSED or {p.user_id for p in participants} != {uid, target}:
        raise CallbackError(403, "Callback not authorized")
    prior = db.query(Call).filter_by(accident_id=accident_id, workflow_slot=key).first()
    if prior is not None:
        if prior.victim_user_id != uid or prior.callback_target_id != target or prior.callback_origin_id != sid or prior.victim_login != login:
            raise CallbackError(409, "Request identifier already used")
        db.commit()
        return prior
    now = datetime.utcnow()
    active = (db.query(Call.id).join(Member).filter(Call.status.in_(ACTIVE), Member.user_id.in_([uid, target]),
              Member.status.in_(("PENDING", "RINGING", "ACCEPTED", "CONNECTED"))).with_for_update().first())
    if active is not None:
        raise CallbackError(409, "An active call already exists")
    recent = db.query(Call.id).filter(Call.victim_user_id == uid, Call.callback_target_id.isnot(None),
                                     Call.created_at >= now - timedelta(seconds=60)).with_for_update().first()
    if recent is not None:
        raise CallbackError(429, "Wait 60 seconds before another callback")
    available = db.query(CallDevice.installation).filter(CallDevice.user_id == target, CallDevice.expires > now).first() is not None
    call = Call(accident_id=accident_id, workflow_slot=key, callback_target_id=target, callback_origin_id=sid,
                victim_user_id=uid, victim_login=login, livekit_room_name="callback_" + uuid4().hex,
                status="RINGING", invitation_started_at=now, revision=1)
    db.add(call); db.flush()
    db.add_all([Member(session_id=call.id, user_id=uid, participant_role="victim", status="PENDING"),
                Member(session_id=call.id, user_id=target, participant_role="responder",
                       status="RINGING" if available else "MISSED", failure_reason=None if available else "No registered device")])
    db.flush()
    if available:
        queue(db, call, "INVITATION", [target])
    else:
        close(db, call, "ALL_CONTACTS_UNREACHABLE", "No eligible registered devices")
    db.commit()
    return call
