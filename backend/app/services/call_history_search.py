"""History search over participant-scoped sessions. No phone numbers in list responses."""
from datetime import datetime, timezone

from sqlalchemy import and_, or_, case, func, select
from sqlalchemy.orm import aliased

from app.models import Accident, Vehicle, User, EmergencyContact as Contact
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member
from app.services import call_callback_service as callback
from app.services.call_history_service import query, missed_condition, millis
from app.services.call_history_policy import outcome
from app.services.call_retry_service import SLOTS, attempt_number


LABELS = {
    "COMPLETED": "completed connected", "MISSED": "missed call", "REJECTED": "declined rejected",
    "CANCELLED": "cancelled", "UNANSWERED": "not answered unanswered expired",
    "FAILED": "call failed", "ENDED_UNVERIFIED": "connection not verified",
    "ANSWERED_ELSEWHERE": "answered by another contact answered elsewhere",
}


def result_code(uid):
    # Same precedence as call_history_policy.outcome, evaluated before pagination.
    return case(
        (Member.status == "REJECTED", "REJECTED"),
        (Member.status == "ALREADY_CONNECTED", "ANSWERED_ELSEWHERE"),
        (Call.status == "CANCELLED", "CANCELLED"),
        (missed_condition(uid), "MISSED"),
        (Call.status.in_(("EXPIRED", "ALL_CONTACTS_UNREACHABLE")), "UNANSWERED"),
        (or_(Call.status == "FAILED", Member.status == "FAILED"), "FAILED"),
        (and_(Call.connected_at.isnot(None), or_(Call.victim_user_id == uid,
                                                Call.winning_contact_user_id == uid)), "COMPLETED"),
        else_="ENDED_UNVERIFIED",
    )


def local_bound(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def summary(call, member, seen, uid):
    outgoing = call.victim_user_id == uid
    connected = call.connected_at if outgoing or call.winning_contact_user_id == uid else None
    span = None
    if connected and call.last_media_at and call.ended_at and connected < call.last_media_at <= call.ended_at:
        span = int((call.last_media_at - connected).total_seconds())
    state = outcome(call.status, member.status, outgoing, bool(connected))
    return dict(id=call.id, direction="OUTGOING" if outgoing else "INCOMING", outcome=state,
                created_at_ms=millis(call.created_at), connected_at_ms=millis(connected),
                accepted_at_ms=millis(call.accepted_at if outgoing else member.accepted_at),
                ended_at_ms=millis(call.ended_at), observed_span_seconds=span,
                attempt_number=attempt_number(call), unread=state == "MISSED" and seen is None,
                call_kind="CALLBACK" if call.callback_target_id is not None else "EMERGENCY")


def directory(db, uid):
    # A receiver can only see the caller, never the other recipients. Count original
    # invitees even when one of them answered. A winner does not make a group 1:1.
    other = aliased(Member)
    roster = (db.query(Member.session_id.label("sid"), func.count(other.id).label("size"),
                       func.max(other.user_id).label("peer"))
              .outerjoin(other, and_(other.session_id == Member.session_id, other.user_id != uid))
              .filter(Member.user_id == uid).group_by(Member.session_id).subquery())
    group = and_(Call.victim_user_id == uid, roster.c.size > 1)
    peer_id = case((Call.victim_user_id != uid, Call.victim_user_id),
                   (roster.c.size == 1, roster.c.peer), else_=None)
    # Only an accepted contact saved by this viewer can supply a dialable number.
    # TiDB-compatible contact lookup: aggregate before joining.
    # Preserve viewer ownership, accepted pairing and phone matching.
    saved = (
        db.query(
            Contact.contact_user_id.label("peer_uid"),
            Contact.phone_number.label("peer_phone"),
            func.min(Contact.id).label("saved_id"),
        )
        .filter(
            Contact.user_id == uid,
            Contact.status == "ACCEPTED",
            Contact.paired_at.isnot(None),
        )
        .group_by(Contact.contact_user_id, Contact.phone_number)
        .subquery("saved_contacts")
    )
    consent = (select(Contact.id).where(Contact.user_id == Vehicle.user_id,
               Contact.contact_user_id == case((Vehicle.user_id == uid, User.id), else_=uid),
               Contact.status == "ACCEPTED", Contact.paired_at.isnot(None),
               Contact.phone_number == case((Vehicle.user_id == uid, User.phone_number),
                                            else_=db.get(User, uid).phone_number))
               .correlate(Vehicle, User).exists())
    paired = and_(User.is_active.is_(True), or_(Vehicle.user_id == uid, Vehicle.user_id == User.id), consent)
    eligible = and_(paired, Accident.status != "cancelled", or_(callback.enabled(), Contact.id.isnot(None)))
    title = case((group, "Emergency contacts"), (Contact.name.isnot(None), Contact.name),
                 (User.id.is_(None), "Contact unavailable"), else_=User.full_name)
    q = (query(db, uid).join(roster, roster.c.sid == Call.id)
         .join(Accident, Accident.id == Call.accident_id).join(Vehicle, Vehicle.id == Accident.vehicle_id)
         .outerjoin(User, User.id == peer_id)
         .outerjoin(saved, and_(
             saved.c.peer_uid == User.id,
             saved.c.peer_phone == User.phone_number,
             User.is_active.is_(True),
         ))
         .outerjoin(Contact, Contact.id == saved.c.saved_id)
         .add_columns(group, title, eligible))
    return q, title


def search(db, uid, filters):
    if db.get(User, uid) is None:
        return []
    q, title = directory(db, uid)
    if filters.before_id:
        cursor = query(db, uid).filter(Call.id == filters.before_id).first()
        if cursor is None:
            return []
        previous = cursor[0]
        if previous.created_at:
            q = q.filter(or_(Call.created_at < previous.created_at, Call.created_at.is_(None),
                             and_(Call.created_at == previous.created_at, Call.id < previous.id)))
        else:
            q = q.filter(Call.created_at.is_(None), Call.id < previous.id)
    if filters.start_ms is not None:
        q = q.filter(Call.created_at >= local_bound(filters.start_ms))
    if filters.end_ms is not None:
        q = q.filter(Call.created_at < local_bound(filters.end_ms))
    incoming = Call.victim_user_id != uid
    retry = Call.workflow_slot.in_(SLOTS[1:])
    if filters.direction != "ALL":
        q = q.filter({"MISSED": missed_condition(uid), "INCOMING": incoming,
                      "OUTGOING": ~incoming}[filters.direction])
    if filters.kind != "ALL":
        q = q.filter({"RETRY": retry, "EMERGENCY": Call.callback_target_id.is_(None),
                      "CALLBACK": Call.callback_target_id.isnot(None)}[filters.kind])
    code = result_code(uid)
    if filters.status != "ALL":
        q = q.filter(code == filters.status)
    term = filters.text.strip().lower()
    if term:
        conditions = [func.lower(title).contains(term, autoescape=True),
                      func.lower(User.full_name).contains(term, autoescape=True)]
        digits = "".join(c for c in term if c.isdigit())
        number_search = digits and all(c in "0123456789 +()-." for c in term)
        if number_search:
            conditions.append(Contact.phone_number.contains(digits, autoescape=True))
        # Searching a group by one of its members must not allow recipients to
        # discover other invitees. Only match the owner's currently paired contacts.
        invitee, paired_user, saved = aliased(Member), aliased(User), aliased(Contact)
        matches = [func.lower(saved.name).contains(term, autoescape=True),
                   func.lower(paired_user.full_name).contains(term, autoescape=True)]
        if number_search:
            matches.append(saved.phone_number.contains(digits, autoescape=True))
        member_match = (select(invitee.id)
                        .join(paired_user, invitee.user_id == paired_user.id)
                        .join(saved, saved.contact_user_id == paired_user.id)
                        .where(invitee.session_id == Call.id, invitee.user_id != uid,
                               saved.user_id == uid, saved.status == "ACCEPTED",
                               saved.paired_at.isnot(None), paired_user.is_active.is_(True),
                               saved.phone_number == paired_user.phone_number, or_(*matches))
                        .correlate(Call).exists())
        conditions.append(and_(Call.victim_user_id == uid, Vehicle.user_id == uid,
                               Accident.status != "cancelled", member_match))
        states = [k for k, label in LABELS.items() if term in label]
        if states:
            conditions.append(code.in_(states))
        for label, expr in (("incoming", incoming), ("outgoing", ~incoming),
                            ("emergency call", Call.callback_target_id.is_(None)),
                            ("callback", Call.callback_target_id.isnot(None)), ("automatic retry", retry)):
            if term in label:
                conditions.append(expr)
        for number, slot in enumerate(SLOTS, 1):
            if term in f"emergency · attempt {number}":
                conditions.append(Call.workflow_slot == slot)
        q = q.filter(or_(*conditions))
    rows = q.order_by(Call.created_at.desc(), Call.id.desc()).limit(50).all()
    return [dict(summary(call, member, seen, uid), peer_name=name,
                 is_group=bool(group), can_call=bool(available and not group))
            for call, member, seen, group, name, available in rows]


def enrich_detail(db, uid, entry):
    sid = entry["id"]
    call, _, _, group, name, _ = directory(db, uid)[0].filter(Call.id == sid).one()
    # Only the incident owner and an authorized counterpart may be returned.
    peers = callback.targets(db, uid, sid)
    allowed = {p["user_id"] for p in peers}
    saved = (db.query(Contact).join(User, Contact.contact_user_id == User.id)
             .filter(Contact.user_id == uid, Contact.contact_user_id.in_(allowed), User.is_active.is_(True),
                     Contact.status == "ACCEPTED", Contact.paired_at.isnot(None),
                     Contact.phone_number == User.phone_number).all())
    numbers = {p.contact_user_id: p for p in saved}
    for peer in peers:
        contact = numbers.get(peer["user_id"])
        if contact:
            peer.update(phone=contact.phone_number, name=contact.name, contact_id=contact.id)
    attempts = []
    if call.workflow_slot in SLOTS:
        rows = (query(db, uid).filter(Call.accident_id == call.accident_id, Call.workflow_slot.in_(SLOTS))
                .order_by(Call.workflow_slot).all())
        attempts = [summary(c, m, r, uid) for c, m, r in rows]
    entry.update(peer_name=name, is_group=bool(group), participants=peers, attempts=attempts,
                 callback_targets=peers if callback.enabled() else [])
    return entry
