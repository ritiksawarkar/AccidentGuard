"""Owner-only emergency history. The summary query never materializes a rescue timeline."""
from sqlalchemy import and_, or_, case, select, func
from sqlalchemy.orm import aliased, load_only

from app.models import (Accident as A, Vehicle, Ambulance, Hospital, HospitalEmergencyAlert as Alert,
                        AmbulanceDispatch as Dispatch, AmbulanceStatusHistory as Change, Notification)
from app.models.ambulance_transfer import AmbulancePatientTransfer as Transfer
from app.models.call import EmergencyCallSession as Call, CallParticipant as Member
from app.services.call_history_service import millis
from app.services.call_history_search import directory, local_bound, summary as call_summary

TITLES = {
    "manual_sos": "Manual SOS request", "automatic": "Possible vehicle accident",
    "confirmed_accident": "Confirmed vehicle accident", "test": "Test emergency",
    "false_alarm": "False accident alert",
}
CAUSES = {"skid": "Vehicle skidded", "collision": "Collision with another vehicle",
          "overturned": "Vehicle overturned", "obstacle": "Hit a road obstacle",
          "other": "Other reported cause"}
OUTCOMES = {"resolved": "Resolved", "pending": "Awaiting response", "active": "Active",
            "cancelled": "Cancelled", "incomplete": "Response incomplete",
            "unavailable": "Status unavailable"}
TRIPS = {
    "ASSIGNED": "Ambulance assigned", "EN_ROUTE_TO_VICTIM": "Ambulance on the way",
    "ARRIVED_AT_VICTIM": "Ambulance reached the scene", "PATIENT_PICKED_UP": "Patient picked up",
    "EN_ROUTE_TO_HOSPITAL": "On the way to hospital", "ARRIVED_AT_HOSPITAL": "Reached hospital",
    "HANDOVER_PENDING": "Awaiting hospital handover", "COMPLETED": "Hospital handover completed",
    "REPLACED": "Ambulance replaced", "CANCELLED": "Ambulance trip cancelled",
    "ASSISTANCE_REQUIRED": "Ambulance assistance requested",
}


def owned(db, uid):
    return db.query(A, Vehicle).join(Vehicle, A.vehicle_id == Vehicle.id).filter(Vehicle.user_id == uid)


def state_columns():
    # Indexed, correlated lookups avoid joining all combinations of alerts, trips and calls.
    trip = (select(Dispatch.status).where(Dispatch.accident_id == A.id)
            .order_by(Dispatch.id.desc()).limit(1).correlate(A).scalar_subquery())
    cause = A.reported_cause
    kind = case((and_(cause == "false_alarm", A.status == "cancelled"), "false_alarm"),
                (cause.in_(tuple(CAUSES)), "accident"),
                (A.event_type.in_(("automatic", "confirmed_accident")), "accident"),
                (A.event_type.in_(("test", "manual_sos")), A.event_type), else_="unknown")
    title = case((kind == "false_alarm", TITLES["false_alarm"]),
                 (cause.in_(tuple(CAUSES)), case(CAUSES, value=cause)),
                 else_=case(TITLES, value=A.event_type, else_="Emergency assistance request"))
    outcome = case(
        (A.status == "cancelled", "cancelled"),
        (A.status == "patient_admitted", "resolved"),
        (trip.in_(("CANCELLED", "ASSISTANCE_REQUIRED", "REPLACED")), "incomplete"),
        (or_(A.status.startswith("ambulance_dispatched", autoescape=True), trip.in_(tuple(TRIPS))), "active"),
        (A.status.in_(("pending", "emergency_sent")), "pending"), else_="unavailable")
    return kind, title, outcome, trip


def compact(db, uid):
    kind, title, outcome, trip = state_columns()
    connected = (select(Call.id).join(Member, Member.session_id == Call.id)
                 .where(Call.accident_id == A.id, Member.user_id == uid, Call.connected_at.isnot(None),
                        or_(Call.victim_user_id == uid, Call.winning_contact_user_id == uid))
                 .correlate(A).exists())
    sent = (select(Notification.id).where(Notification.accident_id == A.id,
            Notification.status == "provider_accepted", Notification.sent_at.isnot(None)).correlate(A).exists())
    requested = (select(Alert.id).where(Alert.accident_id == A.id, Alert.status == "PENDING")
                 .correlate(A).exists())
    response = case(
        (A.status == "cancelled", "Emergency cancelled"),
        (A.status == "patient_admitted", "Admitted to hospital"),
        (trip.isnot(None), case(TRIPS, value=trip, else_="Trip status unavailable")),
        (A.status.startswith("ambulance_dispatched", autoescape=True), "Ambulance dispatched"),
        (connected, "Emergency contact reached"),
        (sent, "Alert accepted by notification service"),
        (requested, "Waiting for hospital response"), else_="Response information unavailable")
    query = (owned(db, uid).options(load_only(A.id, A.timestamp, A.status, A.event_type, A.reported_cause,
                                             A.latitude, A.longitude),
                                   load_only(Vehicle.id, Vehicle.name, Vehicle.vehicle_number))
             .add_columns(kind, title, outcome, response,
                          and_(A.latitude.between(-90, 90), A.longitude.between(-180, 180))))
    return query, kind, title, outcome


def serialize(record):
    a, vehicle, kind, title, outcome, response, location = record
    return dict(id=a.id, occurred_ms=millis(a.timestamp), vehicle_id=vehicle.id,
                vehicle=vehicle.name, registration=vehicle.vehicle_number, title=title, kind=kind,
                location_available=bool(location),
                latitude=a.latitude if location else None,
                longitude=a.longitude if location else None,
                outcome=outcome, outcome_label=OUTCOMES[outcome],
                response=response, reported=a.reported_cause in CAUSES)


def search(db, uid, filters):
    q, kind, title, outcome = compact(db, uid)
    if filters.vehicle_id:
        q = q.filter(Vehicle.id == filters.vehicle_id)
    if filters.before_id:
        cursor = owned(db, uid).filter(A.id == filters.before_id).first()
        if cursor is None:
            return dict(rows=[], more=False, vehicles=[])
        prev = cursor[0]
        q = q.filter(or_(A.timestamp < prev.timestamp, A.timestamp.is_(None),
                         and_(A.timestamp == prev.timestamp, A.id < prev.id)) if prev.timestamp
                     else and_(A.timestamp.is_(None), A.id < prev.id))
    if filters.start_ms is not None:
        q = q.filter(A.timestamp >= local_bound(filters.start_ms))
    if filters.end_ms is not None:
        q = q.filter(A.timestamp < local_bound(filters.end_ms))
    if filters.kind != "all":
        q = q.filter(kind == filters.kind)
    if filters.outcome != "all":
        q = q.filter(outcome == filters.outcome)
    text = filters.text.strip().lower()
    if text:
        matches = [func.lower(field).contains(text, autoescape=True) for field in
                   (Vehicle.name, Vehicle.vehicle_number, title, kind, outcome)]
        labels = [code for code, label in OUTCOMES.items() if text in label.lower()]
        if labels:
            matches.append(outcome.in_(labels))
        if text.lstrip("#").isascii() and text.lstrip("#").isdigit() and len(text) <= 10:
            matches.append(A.id == int(text.lstrip("#")))
        if filters.location_ids:
            # Local address lookup supplies matches only, never a substitute for owned().
            matches.append(A.id.in_([i for i in filters.location_ids if 0 < i <= 2147483647]))
        q = q.filter(or_(*matches))
    records = q.order_by(A.timestamp.desc(), A.id.desc()).limit(26).all()
    vehicles = [] if filters.before_id else [
        dict(id=v.id, name=v.name, registration=v.vehicle_number)
        for v in db.query(Vehicle.id, Vehicle.name, Vehicle.vehicle_number)
        .filter(Vehicle.user_id == uid).order_by(Vehicle.name, Vehicle.id)]
    return dict(rows=[serialize(r) for r in records[:25]], more=len(records) > 25, vehicles=vehicles)


def elapsed(start, end):
    if not start or not end or end < start:
        return None
    return int((end - start).total_seconds())


def report(db, uid, incident_id):
    if not 0 < incident_id <= 2147483647:
        return None
    row = owned(db, uid).filter(A.id == incident_id).first()
    if not row:
        return None
    a, _ = row
    head = serialize(compact(db, uid)[0].filter(A.id == a.id).one())
    events, hospitals, trips, notices, calls = [], [], [], [], []
    cancelled = a.status == "cancelled"
    cutoff = a.cancelled_at if cancelled else None

    def event(title, at, note=None, state="done"):
        if cutoff and at and at > cutoff:
            return
        events.append(dict(title=title, at=millis(at), note=note, state=state))

    def fact(section, label, value=None, at=None):
        if value or at:
            section.append(dict(label=label, value=value, at=millis(at)))

    event({"manual_sos": "Manual SOS registered", "automatic": "Automatic alert registered",
           "test": "Test registered"}.get(a.event_type, "Emergency registered"), a.timestamp)
    alert_rows = (db.query(Alert, Hospital).join(Hospital, Hospital.id == Alert.hospital_id)
                  .filter(Alert.accident_id == a.id).order_by(Alert.id).all())
    active = [(alert, h) for alert, h in alert_rows if alert.status in ("DISPATCHED", "ADMITTED")]
    if alert_rows:
        requested = min((x.created_at for x, _ in alert_rows if x.created_at), default=None)
        event("Hospital requests recorded", requested, f"Requests recorded: {len(alert_rows)}")
        fact(hospitals, "Hospital requests", str(len(alert_rows)), requested)
    for status, text in (("CANCELLED", "Requests cancelled"), ("ASSIGNED_ELSEWHERE", "Assigned elsewhere"),
                         ("REJECTED", "Requests declined")):
        count = sum(x.status == status for x, _ in alert_rows)
        if count:
            fact(hospitals, text, str(count))
    if not active:
        fact(hospitals, "Hospital", "No hospital assigned")
    assignments = {alert.id: alert for alert, _ in active}
    for alert, hospital in active:
        fact(hospitals, "Response hospital", hospital.name)
        fact(hospitals, "Address", hospital.address)
        fact(hospitals, "Hospital contact", hospital.phone_number)
        fact(hospitals, "Request recorded", at=alert.created_at)
        fact(hospitals, "Hospital response", "Dispatch recorded", alert.dispatched_at)
        event("Hospital dispatched an ambulance", alert.dispatched_at, hospital.name)
        if alert.status == "ADMITTED":
            admitted = alert.admitted_at
            fact(hospitals, "Admission", "Confirmed", admitted)
            event("Patient admitted", admitted, hospital.name)
        else:
            fact(hospitals, "Admission", "Not recorded")

    transfers = (db.query(Transfer).join(Dispatch, Transfer.original_dispatch_id == Dispatch.id)
                 .filter(Dispatch.accident_id == a.id, Transfer.hospital_id == Dispatch.hospital_id).all())
    replacements = {t.replacement_dispatch_id for t in transfers if t.replacement_dispatch_id}
    for transfer in transfers:
        for field, label in (("assigned_at", "Patient transfer assigned"), ("accepted_at", "Transfer accepted"),
                             ("departed_at", "Transfer journey started"), ("arrived_at", "Reached transfer location"),
                             ("patient_received_at", "Patient received by replacement crew"),
                             ("confirmed_by_hospital_at", "Hospital confirmed transfer"),
                             ("cancelled_at", "Transfer cancelled")):
            at = getattr(transfer, field)
            if at:
                event(label, at, state="cancelled" if field == "cancelled_at" else "done")

    arrival = hospital_at = completed = None
    receiver = aliased(Hospital)
    fleet = (db.query(Dispatch, Ambulance, Hospital, receiver)
             .join(Alert, and_(Dispatch.alert_id == Alert.id, Alert.accident_id == a.id,
                               Alert.hospital_id == Dispatch.hospital_id))
             .join(Ambulance, and_(Ambulance.id == Dispatch.ambulance_id,
                                   Ambulance.hospital_id == Dispatch.hospital_id))
             .join(Hospital, Hospital.id == Dispatch.hospital_id)
             .join(receiver, receiver.id == Dispatch.receiving_hospital_id)
             .filter(Dispatch.accident_id == a.id).order_by(Dispatch.id).all())
    for d, unit, hospital, destination in fleet:
        name = unit.registration_number
        transferred = d.id in replacements
        fact(trips, "Replacement ambulance" if d.replaced_dispatch_id else "Ambulance", name)
        fact(trips, "Assigned hospital", hospital.name)
        # Only the alert's current, patient-visible assignment has a driver snapshot.
        # Never use a live user profile to reconstruct a replaced crew.
        assignment = assignments.get(d.alert_id)
        if assignment and not d.replaced_dispatch_id and not transferred:
            fact(trips, "Initial hospital dispatch", at=assignment.dispatched_at)
        if assignment and d.status not in ("REPLACED", "CANCELLED") and assignment.ambulance_number == name:
            fact(trips, "Driver", assignment.driver_name)
        fact(trips, "Destination", destination.name)
        fact(trips, "Trip status", TRIPS.get(d.status, "Status unavailable"))
        # The replacement dispatch copies transfer timestamps into scene fields.
        # These must never become a second patient pickup or scene response metric.
        for field, label in (("assigned_at", "Ambulance assigned"), ("accepted_at", "Ambulance on the way"),
                             ("victim_arrived_at", "Ambulance reached the scene"), ("picked_up_at", "Patient picked up"),
                             ("hospital_arrived_at", "Reached hospital"), ("completed_at", "Hospital handover completed"),
                             ("cancelled_at", "Ambulance trip cancelled")):
            at = getattr(d, field)
            if not at or (transferred and field in ("victim_arrived_at", "picked_up_at", "accepted_at")):
                continue
            fact(trips, label, at=at)
            event(label, at, name, "cancelled" if field == "cancelled_at" else "done")
        if not transferred and elapsed(a.timestamp, d.victim_arrived_at) is not None:
            arrival = min(arrival or d.victim_arrived_at, d.victim_arrived_at)
        if d.hospital_arrived_at:
            hospital_at = d.hospital_arrived_at
            fact(hospitals, "Hospital arrival", destination.name, hospital_at)
        if d.status == "COMPLETED":
            completed = d.completed_at
    if not fleet:
        for alert, hospital in active:
            if alert.ambulance_number:
                fact(trips, "Ambulance", alert.ambulance_number, alert.dispatched_at)
                fact(trips, "Assigned hospital", hospital.name)
                fact(trips, "Driver", alert.driver_name)
        if not trips:
            fact(trips, "Ambulance", "No ambulance assigned" if not active else "Identifier unavailable")
    else:
        for change in db.query(Change).filter(Change.dispatch_id.in_([d.id for d, *_ in fleet]),
                Change.new_status.in_(("EN_ROUTE_TO_HOSPITAL", "HANDOVER_PENDING", "REPLACED", "ASSISTANCE_REQUIRED"))):
            event(TRIPS[change.new_status], change.created_at,
                  state="failed" if change.new_status == "ASSISTANCE_REQUIRED" else "done")

    status_labels = {"queued": "Alert queued", "provider_accepted": "Alert accepted by notification service",
                     "failed": "Alert failed", "unavailable": "Notification unavailable", "skipped": "Alert skipped"}
    for state, count, stamp in (db.query(Notification.status, func.count(Notification.id), func.min(Notification.sent_at))
                                .filter(Notification.accident_id == a.id).group_by(Notification.status)):
        label = status_labels.get(state, "Notification status unavailable")
        fact(notices, label, str(count), stamp)
        event(label, stamp, f"Notifications: {count}",
              {"provider_accepted": "done", "failed": "failed", "queued": "pending"}.get(state, "unknown"))

    history, _ = directory(db, uid)
    for call, member, seen, group, name, _ in history.filter(Call.accident_id == a.id).order_by(Call.id.desc()):
        item = call_summary(call, member, seen, uid)
        item.update(peer_name=name, is_group=bool(group))
        calls.append(item)
        label = "Callback" if call.callback_target_id is not None else "Emergency call"
        attempt = item["attempt_number"]
        event(label + (f" · Attempt {attempt}" if attempt else ""), call.created_at, name,
              {"FAILED": "failed", "CANCELLED": "cancelled", "MISSED": "failed", "UNANSWERED": "failed",
               "ENDED_UNVERIFIED": "unknown", "REJECTED": "failed"}.get(item["outcome"], "done"))
        if item["connected_at_ms"] and item["outcome"] == "COMPLETED":
            event("Call connected", call.connected_at, name)
    ongoing = (db.query(Call).join(Member, Member.session_id == Call.id)
               .filter(Call.accident_id == a.id, Member.user_id == uid, Call.status.in_(("RINGING", "CONNECTING", "CONNECTED"))))
    for call in ongoing:
        event("Call started", call.created_at)
        connected = call.connected_at and uid in (call.victim_user_id, call.winning_contact_user_id)
        if connected:
            event("Call connected", call.connected_at)
        fact(notices, "Active call", "Connection verified" if connected else "Connection pending", call.created_at)

    if cancelled:
        event("False alarm cancelled" if head["kind"] == "false_alarm" else "Emergency cancelled",
              cutoff, state="cancelled")
    elif head["outcome"] == "pending" and any(x.status == "PENDING" for x, _ in alert_rows):
        event("Awaiting hospital response", None, state="pending")
    elif head["outcome"] == "active":
        event("Emergency in progress", None, state="pending")
    elif head["outcome"] == "resolved" and not any(x.status == "ADMITTED" for x, _ in active):
        event("Patient admitted", None)

    events.sort(key=lambda e: (e["at"] is None, e["at"] or 0))
    # Hospital arrival, admission and a completed handover are separate facts.
    total = elapsed(a.timestamp, completed) if head["outcome"] == "resolved" else None
    return dict(record=head, event_type=a.event_type, cause=a.reported_cause if a.reported_cause in CAUSES else None,
                latitude=a.latitude if head["location_available"] else None,
                longitude=a.longitude if head["location_available"] else None,
                source=a.location_source if a.location_source in ("phone", "vehicle") else None,
                impact_g=a.impact_g if a.impact_g is not None and 0 <= a.impact_g <= 10000 else None,
                events=events, hospitals=hospitals, trips=trips, notices=notices, calls=calls,
                arrival_seconds=elapsed(a.timestamp, arrival), total_seconds=total,
                hospital_seconds=elapsed(a.timestamp, hospital_at),
                editable=a.status in ("cancelled", "patient_admitted") and a.event_type not in ("manual_sos", "test"))
