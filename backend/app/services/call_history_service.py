"""Participant-scoped terminal history; no room names, tokens or contact phone numbers."""
from datetime import datetime, timezone
from sqlalchemy import and_, or_
from sqlalchemy.orm import joinedload
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member, CallHistoryRead
from app.services.call_history_policy import outcome

TERMINAL = ("ENDED", "CANCELLED", "EXPIRED", "FAILED", "ALL_CONTACTS_UNREACHABLE")


def millis(value):
    if value is None:
        return None
    return int((value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp() * 1000)


def query(db, uid):
    return (db.query(Call, Member, CallHistoryRead)
            .join(Member, Member.session_id == Call.id)
            .outerjoin(CallHistoryRead, CallHistoryRead.participant_id == Member.id)
            .filter(Member.user_id == uid, Call.status.in_(TERMINAL)))


def missed_condition(uid):
    # Mirrors the existing policy's incoming MISSED classification, including precedence.
    return and_(Call.victim_user_id != uid, Call.status != "CANCELLED",
                Member.status.notin_(("REJECTED", "ALREADY_CONNECTED")),
                or_(Member.status == "MISSED", Call.status.in_(("EXPIRED", "ALL_CONTACTS_UNREACHABLE"))))


def serialize(db, uid, record, consent):
    call, member, seen = record
    outgoing = call.victim_user_id == uid
    connected = bool(call.connected_at and (outgoing or call.winning_contact_user_id == uid))
    peer = call.winner if outgoing else call.victim
    if outgoing and call.callback_target_id is not None and peer is None:
        from app.models import User
        peer = db.get(User, call.callback_target_id)
    # Last simultaneous presence observed by the existing trusted LiveKit poller.
    # This is an observed span, not cumulative audio time; never use acceptance/end alone.
    span = None
    if connected and call.last_media_at and call.ended_at and call.connected_at < call.last_media_at <= call.ended_at:
        span = int((call.last_media_at - call.connected_at).total_seconds())
    state = outcome(call.status, member.status, outgoing, connected)
    if call.callback_target_id is not None:
        owner = call.accident.vehicle.user_id if call.accident and call.accident.vehicle else None
        accident_access = owner == uid or (owner is not None and consent(db, owner, uid))
    else:
        accident_access = outgoing or consent(db, call.victim_user_id, uid)
    from app.services.call_retry_service import attempt_number
    attempt = attempt_number(call)
    # Root is visible only to an original participant; callbacks remain separate.
    root_id = (db.query(Call.id).join(Member).filter(Call.accident_id == call.accident_id,
               Call.workflow_slot == "emergency:1", Member.user_id == uid).scalar() if attempt else None)
    return dict(id=call.id, attempt_number=attempt, workflow_root_id=root_id, direction="OUTGOING" if outgoing else "INCOMING",
                peer_name=peer.full_name if peer else "Emergency contacts", outcome=state,
                created_at_ms=millis(call.created_at), connected_at_ms=millis(call.connected_at) if connected else None,
                accepted_at_ms=millis(member.accepted_at if not outgoing else call.accepted_at),
                ended_at_ms=millis(call.ended_at), observed_span_seconds=span,
                accident_id=call.accident_id if accident_access else None,
                call_kind="CALLBACK" if call.callback_target_id is not None else "EMERGENCY",
                unread=state == "MISSED" and seen is None)


def page(db, uid, consent, before_id=0, missed_only=False):
    q = query(db, uid).options(joinedload(Call.victim), joinedload(Call.winner))
    if before_id > 0:
        q = q.filter(Call.id < before_id)
    if missed_only:
        q = q.filter(missed_condition(uid))
    return [serialize(db, uid, record, consent) for record in q.order_by(Call.id.desc()).limit(50).all()]


def detail(db, uid, sid, consent):
    record = query(db, uid).filter(Call.id == sid).first()
    return serialize(db, uid, record, consent) if record else None


def unread_count(db, uid):
    return query(db, uid).filter(missed_condition(uid), CallHistoryRead.participant_id.is_(None)).count()


def accident_summary(db, uid, sid, consent):
    """Fresh participant + pairing authorization; return only incident summary fields."""
    from app.models import Accident, Vehicle
    record = query(db, uid).filter(Call.id == sid).first()
    if record is None:
        return None
    call, member, seen = record
    owner = call.victim_user_id
    if call.callback_target_id is not None:
        owner = call.accident.vehicle.user_id if call.accident and call.accident.vehicle else None
    if owner is None or (uid != owner and not consent(db, owner, uid)):
        return None
    accident = (db.query(Accident).join(Vehicle, Vehicle.id == Accident.vehicle_id)
                .filter(Accident.id == call.accident_id, Vehicle.user_id == owner).first())
    if accident is None:
        return None
    return dict(accident_id=accident.id, status=accident.status,
                occurred_at_ms=millis(accident.timestamp), location_source=accident.location_source,
                impact_g=accident.impact_g)


def mark_read(db, uid, sid):
    # Match call worker lock order: session first, then participant. Serialize same-row writes.
    call = db.query(Call).filter(Call.id == sid, Call.status.in_(TERMINAL)).with_for_update().first()
    if call is None:
        return False
    member = db.query(Member).filter_by(session_id=sid, user_id=uid).with_for_update().first()
    if member is None:
        return False
    if db.query(CallHistoryRead).filter_by(participant_id=member.id).with_for_update().first() is None:
        db.add(CallHistoryRead(participant_id=member.id, read_at=datetime.utcnow()))
    db.commit()
    return True
